# %% [markdown]
# # AN-0009: 새 브리프 카드 검증 (체인 위치, 분류 단위가격, 평소 가격 복귀)
#
# 기록: docs/analysis/0009-new-brief-cards.md (통과 기준은 결과 전에 적었다)
# 데이터: Neon 관측 테이블 price_observations, price_products (ADR-0018). 읽기 전용으로 접속한다.
#         backend/.env.neon의 DATABASE_URL을 쓴다. 저장소에는 넣지 않는다.
# 출처: 한국소비자원 참가격(공공데이터포털 15158701)

# %%
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import dotenv_values
from sqlalchemy import create_engine, text

from flowdeck.chamgagyeok.derive import regular_price, unit_label, unit_price
from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.db import sqlalchemy_url

HERE = Path(__file__).parent
pd.set_option("display.width", 200)
# AN-0008이 쓴 마지막 조사일. C4'는 이 뒤만 채점한다
AN0008_LAST = pd.Timestamp("2026-10-23")

url = dotenv_values(HERE.parent / "backend" / ".env.neon")["DATABASE_URL"]
engine = create_engine(sqlalchemy_url(url))
with engine.connect() as c:
    c.execute(text("set transaction read only"))
    obs = pd.read_sql(text("select survey_date, chain, good_id, price, sale from price_observations"), c)
    products = pd.read_sql(text("select * from price_products"), c).set_index("good_id")

obs["survey_date"] = pd.to_datetime(obs.survey_date)
obs = obs[obs.chain.isin(CHAINS)]
dates = sorted(obs.survey_date.unique())
print(f"조사일 {len(dates)}개 {dates[0]:%Y-%m-%d} ~ {dates[-1]:%Y-%m-%d}, 관측 {len(obs):,}건")

# 체인 가격(점포 중앙값)과 체인 세일 표기(Y가 하나라도 있으면 True, N만 있으면 False)
price = obs.groupby(["good_id", "survey_date", "chain"]).price.median().unstack("chain")[list(CHAINS)]
sale = (
    obs.dropna(subset=["sale"])
    .assign(sale=lambda d: d.sale.astype(bool))
    .groupby(["good_id", "survey_date", "chain"])
    .sale.max()
    .unstack("chain")
    .reindex(columns=list(CHAINS))
)
full = price.reindex(pd.MultiIndex.from_product([price.index.levels[0], dates], names=price.index.names))
g = full.groupby(level="good_id")
nxt = g.shift(-1)
n_chains = full.notna().sum(axis=1)
ok = n_chains >= 3


def rate(s: pd.Series) -> str:
    return f"{s.mean():.3f} (n={len(s):,})"


# %% [markdown]
# ## 1. 체인 가격 위치 지수 (D1, D2, D3)

# %%
rel = np.log(full[ok].div(full[ok].median(axis=1), axis=0))
index = rel.groupby(level="survey_date").mean()  # 조사일 x 체인
counts = rel.notna().groupby(level="survey_date").sum()
print("위치 지수 (마지막 조사일, %):", (100 * (np.exp(index.iloc[-1]) - 1)).round(1).to_dict())
print("체인별 상품 수 중앙값:", counts.median().to_dict())

idx_next = index.shift(-1)
both = idx_next.notna().all(axis=1)
d1 = index[both].idxmin(axis=1) == idx_next[both].idxmin(axis=1)
print("D1 전체 최저가 체인 유지:", rate(d1))
print("   최저가 체인:", index.idxmin(axis=1).value_counts().to_dict())

pairs = pd.DataFrame({"now": index.stack(), "next": idx_next.stack()}).dropna()
d2 = (pairs["next"] - pairs["now"]).abs() <= 0.02
print("D2 위치 지수 ±2%p 유지:", rate(d2))
print("   (참고) ±1%p:", rate((pairs["next"] - pairs["now"]).abs() <= 0.01))

base = index.shift(6)
change = (index - base).stack()
later = (idx_next - base).stack()
d3_events = change[change.abs() >= 0.02].index.intersection(later.dropna().index)
d3 = pd.Series(
    [np.sign(later[i]) == np.sign(change[i]) and abs(later[i]) >= 0.01 for i in d3_events], dtype=bool
)
print("D3 위치 변화(12주 2%p 이상) 다음 조사에도 유지:", rate(d3))

# %% [markdown]
# ## 2. 분류별 단위가격 최저 상품 (E1)

# %%
low = full.min(axis=1)[ok]
info = products.reindex(low.index.get_level_values("good_id"))
unit = pd.Series(
    [
        unit_price(p, a, u, b, bu)
        for p, a, u, b, bu in zip(
            low.values, info.total_amount, info.total_unit, info.base_amount, info.base_unit, strict=True
        )
    ],
    index=low.index,
)
label = pd.Series(
    [unit_label(b, bu) for b, bu in zip(info.base_amount, info.base_unit, strict=True)], index=low.index
)
units = pd.DataFrame(
    {"unit": unit, "label": label, "category": info.category.values}, index=low.index
).dropna()
units = units.reset_index()
e1_hits = []
for (cat, lab), grp in units.groupby(["category", "label"]):
    by_date = {d: s.set_index("good_id").unit for d, s in grp.groupby("survey_date")}
    for i, d in enumerate(dates[:-1]):
        now, then = by_date.get(d), by_date.get(dates[i + 1])
        if now is None or then is None or len(now) < 3 or len(then) < 3:
            continue
        winners = set(now[now == now.min()].index)
        if not winners & set(then.index):
            continue
        e1_hits.append(bool(winners & set(then[then == then.min()].index)))
e1 = pd.Series(e1_hits, dtype=bool)
print("E1 분류별 단위가격 최저 상품 유지:", rate(e1))
print("   분류·기준량 묶음 수:", units.groupby(["category", "label"]).ngroups)

# %% [markdown]
# ## 3. 평소 가격보다 크게 낮은 가격이 돌아오나 (F1)

# %%
f1_rows = []
for good, frame in full.groupby(level="good_id"):
    frame = frame.droplevel("good_id")
    sales = sale.loc[good] if good in sale.index.get_level_values(0) else None
    for chain in CHAINS:
        series = frame[chain]
        history: list[tuple[float, bool | None]] = []
        for i, d in enumerate(dates):
            p = series.get(d)
            if p is None or np.isnan(p):
                continue
            flag = None
            if sales is not None and d in sales.index and not pd.isna(sales.at[d, chain]):
                flag = bool(sales.at[d, chain])
            history.append((p, flag))
            reg = regular_price(history)
            if reg is None or p > 0.9 * reg or i + 1 >= len(dates):
                continue
            p1 = series.get(dates[i + 1])
            if p1 is None or np.isnan(p1):
                continue
            f1_rows.append({"chain": chain, "back": p1 >= 0.975 * reg, "sale": flag})
f1 = pd.DataFrame(f1_rows)
print("F1 평소 가격보다 10% 이상 낮음 → 다음 조사에 돌아옴:", rate(f1.back))
print("   체인별:", f1.groupby("chain").back.agg(["mean", "size"]).round(3).to_dict("index"))
print("   세일 표기별:", f1.groupby(f1.sale.astype(str)).back.agg(["mean", "size"]).round(3).to_dict("index"))

# %% [markdown]
# ## 4. C4' 이마트·현대백화점 인상 유지 (AN-0008 뒤 조사일만)

# %%
prev = g.shift(1)
c4 = []
for chain in ("이마트", "현대백화점"):
    p0, p, p1 = prev[chain], full[chain], nxt[chain]
    rise = p0.notna() & p.notna() & (p >= 1.05 * p0) & p1.notna()
    when = full.index.get_level_values("survey_date")
    rise &= when > AN0008_LAST
    c4 += list((p1 >= 1.025 * p0)[rise])
c4 = pd.Series(c4, dtype=bool)
print("C4' AN-0008 뒤 조사일:", [f"{d:%Y-%m-%d}" for d in dates if d > AN0008_LAST])
print("C4' 인상 유지:", rate(c4) if len(c4) else "판정 0건")
