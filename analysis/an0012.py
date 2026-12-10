# %% [markdown]
# # AN-0012: 한 체인이 먼저 올리면, 한 제조사 상품이 여럿 오르면, 나머지도 따라 오르나
#
# 기록: docs/analysis/0012-chain-and-maker-spread.md (규칙은 결과 전에 커밋했다, PR #89)
# 데이터: Neon 관측 테이블 (읽기 전용), 참가격 상품 정보 응답(제조사 코드)
# 출처: 한국소비자원 참가격(공공데이터포털 15158701)

# %%
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from statistics import median

import numpy as np
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.db import sqlalchemy_url

HERE = Path(__file__).resolve().parent
PRODUCT_XML = HERE / "data/external/chamgagyeok/api/getProductInfoSvc.do/all.xml"
RAISED = 1.03
LOOKBACK = 4
S1_AHEAD, S2_AHEAD = 4, 6
THRESHOLD = 0.50
MIN_DATES, MIN_SIGNALS = 10, 30
BOOT = 2000

url = dotenv_values(HERE.parent / "backend" / ".env.neon")["DATABASE_URL"]
with create_engine(sqlalchemy_url(url)).connect() as c:
    c.execute(text("set transaction read only"))
    obs = c.execute(
        text("select survey_date, chain, good_id, price, sale from price_observations")
    ).all()

dates = sorted({str(d) for d, *_ in obs})
index = {d: i for i, d in enumerate(dates)}
T = len(dates)
stores, sales = defaultdict(list), defaultdict(list)
for day, chain, good, p, sale in obs:
    if chain in CHAINS:
        stores[(good, index[str(day)], chain)].append(p)
        sales[(good, index[str(day)], chain)].append(sale)
price = {k: median(v) for k, v in stores.items()}
goods = sorted({k[0] for k in price})
print(f"조사 {T}회 ({dates[0]} ~ {dates[-1]}), 상품 {len(goods)}개")

maker = {
    item.findtext("goodId"): item.findtext("productEntpCode")
    for item in ET.parse(PRODUCT_XML).getroot().iter("item")
}


def risen(good, t, chain):
    """t의 체인 가격이 직전 네 조사(2개 이상) 최댓값의 103% 이상."""
    p = price.get((good, t, chain))
    if p is None or t < 1:
        return False
    prev = [
        price[(good, s, chain)] for s in range(max(0, t - LOOKBACK), t) if (good, s, chain) in price
    ]
    return len(prev) >= 2 and p >= RAISED * max(prev)


R = {(g, t, ch): risen(g, t, ch) for g in goods for t in range(T) for ch in CHAINS}


def sellers(g, t):
    return [ch for ch in CHAINS if (g, t, ch) in price]


def any_rise(g, t):
    return any(R[(g, t, ch)] for ch in CHAINS)


rng = np.random.default_rng(0)


def p_value(diffs) -> float:
    """한쪽 부트스트랩 p값: 기준선과의 차이가 0 이하인 재표본 비율 (ADR-0025 4절). 0이 되지 않게 +1."""
    return (sum(d <= 0 for d in diffs) + 1) / (len(diffs) + 1)


def boot(rows, base_by_date, pooled):
    """rows: (신호 조사일, 맞음). 신호 조사일 단위 블록 부트스트랩."""
    by = defaultdict(lambda: [0, 0])
    for t, hit in rows:
        by[t][0] += hit
        by[t][1] += 1
    keys = list(by)
    base = {t: base_by_date.get(t, pooled) for t in keys}
    n_all = sum(v[1] for v in by.values())
    rate = sum(v[0] for v in by.values()) / n_all
    base_rate = sum(base[t] * by[t][1] for t in keys) / n_all
    rates, diffs = [], []
    for _ in range(BOOT):
        pick = [keys[i] for i in rng.integers(0, len(keys), len(keys))]
        h, n = sum(by[k][0] for k in pick), sum(by[k][1] for k in pick)
        rates.append(h / n)
        diffs.append(h / n - sum(base[k] * by[k][1] for k in pick) / n)
    lo, hi = np.percentile(rates, [2.5, 97.5])
    boot.p = p_value(diffs)
    return rate, lo, hi, base_rate, tuple(np.percentile(diffs, [2.5, 97.5])), len(keys)


def grade(rate, lo, d, n_dates, n_signals):
    if rate < THRESHOLD:
        return "탈락"
    if lo >= THRESHOLD and d[0] > 0 and n_dates >= MIN_DATES and n_signals >= MIN_SIGNALS:
        return "검증됨"
    return "근거 약함"


def report(name, rows, base_rows, n_signals):
    base_by = defaultdict(lambda: [0, 0])
    for t, hit in base_rows:
        base_by[t][0] += hit
        base_by[t][1] += 1
    pooled = sum(v[0] for v in base_by.values()) / sum(v[1] for v in base_by.values())
    base_by_date = {t: v[0] / v[1] for t, v in base_by.items()}
    rate, lo, hi, base_rate, d, n_dates = boot(rows, base_by_date, pooled)
    g = grade(rate, lo, d, n_dates, n_signals)
    print(
        f"{name}: {rate:.3f} ({lo:.3f}~{hi:.3f}), 판정 {len(rows)}, 신호 {n_signals}, 신호 조사일 {n_dates}"
    )
    print(
        f"   기준선 {base_rate:.3f} (전체 {pooled:.3f}, 판정 {len(base_rows)}), 차이 {d[0]:+.3f}~{d[1]:+.3f} → {g}, p {boot.p:.4f}"
    )
    return rate, lo, hi, base_rate, d, g


# %% S1 체인 따라 올림
s1, s1_base, s1_signals = [], [], 0
for g in goods:
    for t in range(LOOKBACK, T - S1_AHEAD):
        sold = sellers(g, t)
        if len(sold) < 3 or any(any_rise(g, s) for s in range(t - LOOKBACK, t)):
            continue
        first = [ch for ch in sold if R[(g, t, ch)]]
        rows = s1 if first else s1_base
        s1_signals += bool(first)
        for ch in sold:
            if R[(g, t, ch)]:
                continue
            hit = any(R[(g, t + k, ch)] for k in range(1, S1_AHEAD + 1))
            rows.append((t, hit))
s1_result = report("S1 체인 따라 올림", s1, s1_base, s1_signals)

# %% S2 제조사 번짐
by_maker = defaultdict(list)
for g in goods:
    if maker.get(g):
        by_maker[maker[g]].append(g)
by_maker = {m: gs for m, gs in by_maker.items() if len(gs) >= 3}
print(
    f"제조사 코드 있는 상품 {sum(1 for g in goods if maker.get(g))}/{len(goods)}, 상품 3개 이상 제조사 {len(by_maker)}곳"
)


def wave(m, t):
    return sum(sum(R[(g, t, ch)] for ch in CHAINS) >= 2 for g in by_maker[m]) >= 2


s2, s2_base, s2_signals, s2_dates = [], [], 0, set()
for m, gs in by_maker.items():
    for t in range(LOOKBACK, T - S2_AHEAD):
        prior = any(wave(m, s) for s in range(t - LOOKBACK, t))
        signal = wave(m, t) and not prior
        if not signal and (prior or wave(m, t)):
            continue  # 신호도 아니고 기준선(t-4 ~ t에 신호 없음)도 아님
        s2_signals += signal
        for g in gs:
            if not sellers(g, t) or any(any_rise(g, s) for s in range(t - LOOKBACK, t + 1)):
                continue
            hit = any(any_rise(g, t + k) for k in range(1, S2_AHEAD + 1))
            (s2 if signal else s2_base).append((t, hit))
s2_result = report("S2 제조사 번짐", s2, s2_base, s2_signals)

# %% S3 행사 줄어듦 (기술 통계)
share = {True: [0, 0], False: [0, 0]}
for g in goods:
    for t in range(LOOKBACK, T):
        for ch in sellers(g, t):
            flags = [f for s in range(t - LOOKBACK, t) for f in sales.get((g, s, ch), [])]
            known = [f for f in flags if f is not None]
            share[R[(g, t, ch)]][0] += sum(known)
            share[R[(g, t, ch)]][1] += len(known)
for k, label in ((True, "올린 (상품, 체인)"), (False, "안 올린 (상품, 체인)")):
    h, n = share[k]
    print(f"S3 {label}: 직전 네 조사 행사 비율 {h / n:.3f} (행사 표시 있는 관측 {n})")
