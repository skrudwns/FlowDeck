# %% [markdown]
# # AN-0010: 브리프 카드를 기준선과 구간으로 다시 평가
#
# 기록: docs/analysis/0010-baselines-and-intervals.md (기준선과 등급 규칙은 결과 전에 적었다)
# 데이터: Neon 관측 테이블 price_observations, price_products (ADR-0018). 읽기 전용으로 접속한다.
# 출처: 한국소비자원 참가격(공공데이터포털 15158701)

# %%
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

from flowdeck.chamgagyeok.derive import unit_label, unit_price
from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.db import sqlalchemy_url

HERE = Path(__file__).resolve().parent
pd.set_option("display.width", 200)
AN0008_LAST = pd.Timestamp("2026-10-23")
BOOT = 2000
MIN_DATES = 10

url = dotenv_values(HERE.parent / "backend" / ".env.neon")["DATABASE_URL"]
with create_engine(sqlalchemy_url(url)).connect() as c:
    c.execute(text("set transaction read only"))
    obs = pd.read_sql(text("select survey_date, chain, good_id, price from price_observations"), c)
    products = pd.read_sql(text("select * from price_products"), c).set_index("good_id")
obs["survey_date"] = pd.to_datetime(obs.survey_date)
obs = obs[obs.chain.isin(CHAINS)]
dates = sorted(obs.survey_date.unique())
price = obs.groupby(["good_id", "survey_date", "chain"]).price.median().unstack("chain")[list(CHAINS)]
full = price.reindex(pd.MultiIndex.from_product([price.index.levels[0], dates], names=price.index.names))
g = full.groupby(level="good_id")
prev, nxt = g.shift(1), g.shift(-1)
n_now = full.notna().sum(axis=1)
n_next = nxt.notna().sum(axis=1)
print(f"조사일 {len(dates)}개, 관측 {len(obs):,}건")


def min_set(df: pd.DataFrame) -> pd.DataFrame:
    return df.eq(df.min(axis=1), axis=0) & df.notna()


rng = np.random.default_rng(0)


def p_value(diffs) -> float:
    """한쪽 부트스트랩 p값: 기준선과의 차이가 0 이하인 재표본 비율 (ADR-0025 4절). 0이 되지 않게 +1."""
    return (sum(d <= 0 for d in diffs) + 1) / (len(diffs) + 1)


def evaluate(name: str, ev: pd.DataFrame, threshold: float) -> dict:
    """ev: d(카드를 만든 조사일), hit(0/1), base(기준선 적중, 0~1)."""
    by = ev.groupby("d").agg(hit=("hit", "sum"), base=("base", "sum"), n=("hit", "size"))
    rate, base = by.hit.sum() / by.n.sum(), by.base.sum() / by.n.sum()
    rates, diffs = [], []
    for _ in range(BOOT):
        pick = by.iloc[rng.integers(0, len(by), len(by))]
        r, b = pick.hit.sum() / pick.n.sum(), pick.base.sum() / pick.n.sum()
        rates.append(r)
        diffs.append(r - b)
    lo, hi = np.percentile(rates, [2.5, 97.5])
    dlo, dhi = np.percentile(diffs, [2.5, 97.5])
    if rate < threshold:
        grade = "탈락"
    elif len(by) >= MIN_DATES and lo >= threshold and dlo > 0:
        grade = "검증됨"
    else:
        grade = "약함"
    out = {
        "카드": name, "적중": round(rate, 3), "구간": f"{lo:.3f}~{hi:.3f}", "기준": threshold,
        "기준선": round(base, 3), "차이 구간": f"{dlo:+.3f}~{dhi:+.3f}", "판정": len(ev),
        "조사일": len(by), "등급": grade, "p": round(p_value(diffs), 4),
    }  # fmt: skip
    print(out)
    return out


results = []

# %% [markdown]
# ## C1, C1b: 최저가 체인 (AN-0008)

# %%
now_min, prev_min, next_min = min_set(full), min_set(prev), min_set(nxt)
habit = min_set(-now_min.astype(int).groupby(level="good_id").cumsum().where(full.notna()))
base_ok = (n_now >= 3) & (n_next >= 3)
judge = base_ok & (now_min & nxt.notna()).any(axis=1)
d_index = full.index.get_level_values("survey_date")
c1 = pd.DataFrame(
    {
        "d": d_index[judge],
        "hit": (now_min & next_min)[judge].any(axis=1).astype(int).values,
        "base": (habit & next_min)[judge].any(axis=1).astype(int).values,
    }
)
results.append(evaluate("C1 이번 조사 최저가 체인", c1, 0.70))
named_b = now_min & prev_min
judge_b = base_ok & named_b.any(axis=1) & (named_b & nxt.notna()).any(axis=1)
c1b = pd.DataFrame(
    {
        "d": d_index[judge_b],
        "hit": (named_b & next_min)[judge_b].any(axis=1).astype(int).values,
        "base": (habit & next_min)[judge_b].any(axis=1).astype(int).values,
    }
)
results.append(evaluate("C1b 두 조사 연속 최저가 체인", c1b, 0.70))

# %% [markdown]
# ## D1, D3: 체인 위치 (AN-0009)

# %%
ok = n_now >= 3
rel = np.log(full[ok].div(full[ok].median(axis=1), axis=0))
index = rel.groupby(level="survey_date").mean()
idx_next = index.shift(-1)
lowest = index.eq(index.min(axis=1), axis=0)
habit_chain = lowest.astype(int).cumsum()
rows = []
for d in index.index[:-1]:
    if idx_next.loc[d].isna().any():
        continue
    nxt_low = idx_next.loc[d].idxmin()
    h = habit_chain.loc[d]
    rows.append({"d": d, "hit": int(index.loc[d].idxmin() == nxt_low), "base": int(h.idxmax() == nxt_low)})
results.append(evaluate("D1 전체 최저가 체인", pd.DataFrame(rows), 0.90))

base6 = index.shift(6)
rows = []
for d in index.index:
    for ch in CHAINS:
        change = index.at[d, ch] - base6.at[d, ch]
        later = idx_next.at[d, ch] - base6.at[d, ch]
        if np.isnan(change) or np.isnan(later) or abs(change) < 0.02:
            continue
        hit = np.sign(later) == np.sign(change) and abs(later) >= 0.01
        rows.append({"d": d, "hit": int(hit), "base": 0.5 * (abs(later) >= 0.01)})
results.append(evaluate("D3 12주 위치 변화", pd.DataFrame(rows), 0.70))

# %% [markdown]
# ## E1: 분류별 단위가격 최저 (AN-0009)

# %%
low = full.min(axis=1)[ok]
info = products.reindex(low.index.get_level_values("good_id"))
units = (
    pd.DataFrame(
        {
            "unit": [
                unit_price(p, a, u, b, bu)
                for p, a, u, b, bu in zip(
                    low.values,
                    info.total_amount,
                    info.total_unit,
                    info.base_amount,
                    info.base_unit,
                    strict=True,
                )
            ],
            "label": [unit_label(b, bu) for b, bu in zip(info.base_amount, info.base_unit, strict=True)],
            "category": info.category.values,
        },
        index=low.index,
    )
    .dropna()
    .reset_index()
)
rows = []
for _, grp in units.groupby(["category", "label"]):
    by_date = {d: s.set_index("good_id").unit for d, s in grp.groupby("survey_date")}
    wins: dict[str, int] = {}
    for i, d in enumerate(dates):
        now = by_date.get(d)
        if now is None:
            continue
        winners = set(now[now == now.min()].index)
        then = by_date.get(dates[i + 1]) if i + 1 < len(dates) else None
        if then is not None and len(now) >= 3 and len(then) >= 3 and winners & set(then.index):
            best = set(then[then == then.min()].index)
            present = {k: v for k, v in wins.items() if k in now.index}
            top = max(present.values()) if present else None
            habit_set = {k for k, v in present.items() if v == top} if present else winners
            rows.append({"d": d, "hit": int(bool(winners & best)), "base": int(bool(habit_set & best))})
        for w in winners:
            wins[w] = wins.get(w, 0) + 1
results.append(evaluate("E1 분류별 단위가격 최저", pd.DataFrame(rows), 0.70))

# %% [markdown]
# ## C4': 이마트·현대백화점 인상 유지 (AN-0008 뒤 조사일만)

# %%
rows = []
for chain in CHAINS:
    p0, p, p1 = prev[chain], full[chain], nxt[chain]
    rise = p0.notna() & p.notna() & (p >= 1.05 * p0) & p1.notna() & (d_index > AN0008_LAST)
    kept = (p1 >= 1.025 * p0)[rise]
    for (good, d), k in kept.items():
        rows.append({"d": d, "chain": chain, "kept": int(k)})
rises = pd.DataFrame(rows)
target = rises[rises.chain.isin(["이마트", "현대백화점"])]
others = rises[~rises.chain.isin(["이마트", "현대백화점"])]
other_rate = others.groupby("d").kept.mean()
c4 = pd.DataFrame({"d": target.d, "hit": target.kept, "base": target.d.map(other_rate).fillna(0)})
results.append(evaluate("C4' 이마트·현대백화점 인상 유지", c4, 0.70))

# %%
print(pd.DataFrame(results).to_string(index=False))
