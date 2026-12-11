# %% [markdown]
# # AN-0011: 제조사 가격 인상 발표는 소매가에 언제 반영되나
#
# 기록: docs/analysis/0011-price-hike-pass-through.md (가설·판정·발표 목록은 결과 전에 커밋했다)
# 데이터: Neon 관측 테이블 (읽기 전용), analysis/an0011_events.csv
# 출처: 한국소비자원 참가격(공공데이터포털 15158701), 각 발표의 보도 기사

# %%
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import numpy as np
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.db import sqlalchemy_url

HERE = Path(__file__).resolve().parent
RAISED = 1.03
DEADLINE = 3  # 시행일 뒤 세 번째 조사
BOOT = 2000
H1_THRESHOLD, H2_THRESHOLD = 0.70, 0.60

events = []
with open(HERE / "an0011_events.csv", encoding="utf-8") as f:
    for row in csv.DictReader(f):
        goods = [g for g in row["good_ids"].split(";") if g]
        if goods:
            events.append({**row, "goods": goods})

url = dotenv_values(HERE.parent / "backend" / ".env.neon")["DATABASE_URL"]
with create_engine(sqlalchemy_url(url)).connect() as c:
    c.execute(text("set transaction read only"))
    obs = c.execute(text("select survey_date, chain, good_id, price from price_observations")).all()
    categories = dict(c.execute(text("select good_id, category from price_products")).all())

stores = defaultdict(list)
for day, chain, good, price in obs:
    if chain in CHAINS:
        stores[(good, str(day), chain)].append(price)
price = {k: median(v) for k, v in stores.items()}
dates = sorted({k[1] for k in price})
goods_all = {k[0] for k in price}
matched_any = {g for e in events for g in e["goods"]}
print(f"발표 {len(events)}건, 짝지은 (발표, 상품) {sum(len(e['goods']) for e in events)}개")


def windows(e):
    """(기준 조사일, 첫 조사일, 마감 조사일까지의 조사일들). 없으면 None."""
    before = [d for d in dates if d < e["announced"]]
    after = [d for d in dates if d >= e["announced"]]
    post = [d for d in dates if d >= e["effective"]]
    if not before or not after or len(post) < DEADLINE:
        return None
    first, deadline = after[0], post[DEADLINE - 1]
    return before[-1], first, [d for d in dates if first <= d <= deadline]


def judge(good, base, first, span):
    """(상품, 체인)마다 (첫 조사에서 올렸나, 마감까지 올렸나, 처음 올린 조사일)."""
    out = {}
    for chain in CHAINS:
        p0 = price.get((good, base, chain))
        if p0 is None or (good, first, chain) not in price:
            continue
        up = [d for d in span if price.get((good, d, chain), 0) >= RAISED * p0]
        out[chain] = (first in up, bool(up), up[0] if up else None)
    return out


h1, h2, order = [], [], defaultdict(list)
for e in events:
    w = windows(e)
    if w is None:
        print(f"  발표 {e['event']} {e['company']}: 시행 뒤 조사일 부족, 뺌")
        continue
    base, first, span = w
    for good in e["goods"]:
        res = judge(good, base, first, span)
        if len(res) >= 3:
            h2.append({"e": e["event"], "hit": int(any(not r[0] for r in res.values()))})
        for chain, (early, later, when) in res.items():
            if not early:
                h1.append({"e": e["event"], "hit": int(later), "good": good, "chain": chain})
            if when:
                order[chain].append(span.index(when))
    # 기준선: 같은 분류, 어떤 발표에도 짝지어지지 않은 상품의 같은 기간
    cats = {categories.get(g) for g in e["goods"]}
    pool = [g for g in goods_all if categories.get(g) in cats and g not in matched_any]
    hits = total = 0
    for good in pool:
        for chain, (early, later, _) in judge(good, base, first, span).items():
            if not early:
                total += 1
                hits += later
    e["base_rate"] = hits / total if total else None
    e["base_n"] = total

rng = np.random.default_rng(0)


def p_value(diffs) -> float:
    """한쪽 부트스트랩 p값: 기준선과의 차이가 0 이하인 재표본 비율 (ADR-0025 4절). 0이 되지 않게 +1."""
    return (sum(d <= 0 for d in diffs) + 1) / (len(diffs) + 1)


def boot(rows, base=None):
    by = defaultdict(lambda: [0, 0])
    for r in rows:
        by[r["e"]][0] += r["hit"]
        by[r["e"]][1] += 1
    keys = list(by)
    rate = sum(v[0] for v in by.values()) / sum(v[1] for v in by.values())
    rates, diffs = [], []
    for _ in range(BOOT):
        pick = [keys[i] for i in rng.integers(0, len(keys), len(keys))]
        h, n = sum(by[k][0] for k in pick), sum(by[k][1] for k in pick)
        rates.append(h / n)
        if base:
            b = sum(base[k] * by[k][1] for k in pick) / n
            diffs.append(h / n - b)
    lo, hi = np.percentile(rates, [2.5, 97.5])
    d = tuple(np.percentile(diffs, [2.5, 97.5])) if base else None
    boot.p = p_value(diffs) if base else None
    return rate, lo, hi, d, len(keys)


# %% 결과
# 같은 분류에 짝 안 지은 상품이 없어 기준선이 없는 발표는 전체 기준선(판정 수 가중)으로 채운다
known = [e for e in events if e.get("base_rate") is not None]
pooled = sum(e["base_rate"] * e["base_n"] for e in known) / sum(e["base_n"] for e in known)
base_by_event = {e["event"]: e.get("base_rate") if e.get("base_rate") is not None else pooled for e in events}
rate, lo, hi, d, n_events = boot(h1, base_by_event)
base_rate = sum(base_by_event[r["e"]] for r in h1) / len(h1)
if rate < H1_THRESHOLD:
    grade = "탈락"
elif n_events >= 10 and lo >= H1_THRESHOLD and d[0] > 0:
    grade = "검증됨"
else:
    grade = "약함"
print(f"H1 곧 오른다: {rate:.3f} ({lo:.3f}~{hi:.3f}), 판정 {len(h1)}, 발표 {n_events}개")
print(f"   기준선 {base_rate:.3f}, 차이 구간 {d[0]:+.3f}~{d[1]:+.3f} → {grade}, p {boot.p:.4f}")
r2, lo2, hi2, _, n2 = boot(h2)
print(f"H2 미리 살 틈: {r2:.3f} ({lo2:.3f}~{hi2:.3f}), 상품 {len(h2)}, 발표 {n2}개")
print("H3 처음 올린 조사(첫 조사=0) 평균:")
for chain in sorted(order, key=lambda c: np.mean(order[c])):
    print(f"   {chain}: {np.mean(order[chain]):.2f} (n={len(order[chain])})")
print("발표별:")
by_e = defaultdict(list)
for r in h1:
    by_e[r["e"]].append(r["hit"])
for e in events:
    k = e["event"]
    if k in by_e:
        b = e["base_rate"]
        print(
            f"   {k} {e['company']} {e['effective']}: {sum(by_e[k])}/{len(by_e[k])} "
            f"(기준선 {b:.2f}, n={e['base_n']})"
            if b is not None
            else f"   {k}: 기준선 없음"
        )
