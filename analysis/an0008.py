# %% [markdown]
# # AN-0008: 참가격 2년치로 가격 브리프 카드 백테스트
#
# 기록: docs/analysis/0008-price-brief-backtest.md (통과 기준은 결과 전에 적었다)
# 데이터: 참가격 Open API 응답 캐시 data/external/chamgagyeok/api/ (chamgagyeok_api.py),
#         KOSIS data/external/kosis/
# 출처: 한국소비자원 참가격(공공데이터포털 15158701), 통계청 소비자물가지수(KOSIS DT_1J22001)

# %%
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from chamgagyeok_api import fetch, rows

HERE = Path(__file__).parent
EXTERNAL = HERE / "data" / "external"
pd.set_option("display.width", 200)

# %% [markdown]
# ## 1. 데이터 (AN-0004와 같은 점포와 조사일)

# %%
STORES = {
    "62": "CU", "150": "GS25", "115": "세븐일레븐",
    "1787": "GS더프레시", "1677": "GS더프레시", "103": "농협", "33": "농협",
    "1520": "롯데슈퍼", "2129": "롯데슈퍼", "682": "신세계백화점", "151": "신세계백화점",
    "707": "이마트", "156": "이마트", "1948": "현대백화점", "55": "현대백화점",
}  # fmt: skip
CHAINS = ["롯데슈퍼", "GS더프레시", "이마트", "현대백화점", "신세계백화점", "농협"]

day = date(2026, 10, 30)
DATES = []
while day >= date(2024, 11, 1):
    key = day.strftime("%Y%m%d")
    if rows(fetch("getProductPriceInfoSvc", goodInspectDay=key, goodId="35")):
        DATES.append(key)
    day -= timedelta(days=7)
DATES.sort()

records = []
for d in DATES:
    for e in STORES:
        records += rows(fetch("getProductPriceInfoSvc", goodInspectDay=d, entpId=e))
hist = pd.DataFrame(records)
hist["date"] = pd.to_datetime(hist.goodInspectDay)
hist["price"] = hist.goodPrice.astype(float)
hist["chain"] = hist.entpId.map(STORES)
hist["sale"] = hist.goodDcYn.map({"Y": True, "N": False})  # 빈칸은 모름(NaN)

products = pd.DataFrame(rows(fetch("getProductInfoSvc.do"))).set_index("goodId")
classes = pd.DataFrame(rows(fetch("getStandardInfoSvc.do", classCode="AL"))).set_index("code")
hist["cls"] = hist.goodId.map(products.goodSmlclsCode).map(classes.codeName)

h = hist[hist.chain.isin(CHAINS)]
price = h.groupby(["goodId", "date", "chain"]).price.median().unstack("chain")[CHAINS]
# 세일 표기: 체인 안에 Y가 하나라도 있으면 Y, N만 있으면 N, 아니면 모름
sale = (
    h.dropna(subset=["sale"])
    .groupby(["goodId", "date", "chain"])
    .sale.max()
    .unstack("chain")
    .reindex(columns=CHAINS)
)
dates = pd.to_datetime(DATES)
print(f"조사일 {len(dates)}개 {DATES[0]} ~ {DATES[-1]}, 상품 {price.index.get_level_values(0).nunique()}개")
print("조사일 간격(일):", pd.Series(dates).diff().dt.days.value_counts().sort_index().to_dict())

# 상품마다 조사일 전체로 펼쳐서 t-1, t+1, t+2를 같은 행에서 본다
full = price.reindex(pd.MultiIndex.from_product([price.index.levels[0], dates], names=price.index.names))
g = full.groupby(level="goodId")
prev, nxt, nxt2 = g.shift(1), g.shift(-1), g.shift(-2)
n_chains = full.notna().sum(axis=1)
ok = n_chains >= 3  # 카드를 만들 수 있는 상품·조사일


def rate(s: pd.Series) -> str:
    return f"{s.mean():.3f} (n={len(s):,})"


# %% [markdown]
# ## 2. C1 최저가 체인, C1b 2회 연속 최저가 체인


# %%
def min_set(df: pd.DataFrame) -> pd.DataFrame:
    return df.eq(df.min(axis=1), axis=0) & df.notna()


now_min, prev_min, next_min = min_set(full), min_set(prev), min_set(nxt)
c1 = ok & (n_chains.groupby(level="goodId").shift(-1) >= 3)
named = now_min[c1]
hit = (named & next_min[c1]).any(axis=1)
# 다음 조사일에 이름 붙인 체인 가격이 없으면 판정하지 않는다
judgeable = (named & nxt[c1].notna()).any(axis=1)
c1_hit = hit[judgeable]
print("C1 최저가 체인 유지:", rate(c1_hit))

named_b = (now_min & prev_min)[c1]
has_b = named_b.any(axis=1) & (named_b & nxt[c1].notna()).any(axis=1)
c1b_hit = (named_b & next_min[c1]).any(axis=1)[has_b]
print("C1b 2회 연속 최저가 체인 유지:", rate(c1b_hit))

winner = named[judgeable].idxmax(axis=1)  # 공동 1위면 앞 체인으로 나눠 센다
print("C1 체인별:", c1_hit.groupby(winner).agg(["mean", "size"]).round(3).to_dict("index"))
print("C1 이름 붙은 체인이 하나뿐인 경우:", rate(c1_hit[named[judgeable].sum(axis=1) == 1]))
# (참고, 기준 밖) 지금까지 최저가였던 횟수가 가장 많은 체인을 말하는 고정 규칙
so_far = now_min.astype(int).groupby(level="goodId").cumsum()
habit = min_set(-so_far.where(full.notna()))  # 가격이 있는 체인 중 횟수가 가장 많은 체인
h_ok = judgeable.index[judgeable]
print(
    "  (참고) 지금까지 가장 자주 최저가였던 체인:", rate((habit.loc[h_ok] & next_min.loc[h_ok]).any(axis=1))
)

# %% [markdown]
# ## 3. C2 시장 가격대 (체인 가격 중앙값)

# %%
med_now, med_next = full.median(axis=1), nxt.median(axis=1)
c2 = ok & (nxt.notna().sum(axis=1) >= 3)
c2_hit = ((med_next / med_now - 1).abs() <= 0.05)[c2]
print("C2 중앙값 ±5% 유지:", rate(c2_hit))
for tol in (0.02, 0.10):
    print(f"  (참고) ±{tol:.0%}:", rate(((med_next / med_now - 1).abs() <= tol)[c2]))


# %% [markdown]
# ## 4. C3 다른 체인보다 크게 싼 가격


# %%
def c3_events(gap: float) -> pd.DataFrame:
    out = []
    for c in CHAINS:
        others = full.drop(columns=c)
        m = others.median(axis=1)
        base = ok & (others.notna().sum(axis=1) >= 2) & full[c].notna()
        p, p1 = full[c], nxt[c]
        ev = base & (p <= (1 - gap) * m) & p1.notna()
        out.append(
            pd.DataFrame(
                {
                    "chain": c,
                    "back": (p1 >= p + (m - p) / 2)[ev],
                    "back2": (nxt2[c] >= p + (m - p) / 2).where(nxt2[c].notna())[ev],
                    "sale": sale[c].reindex(full.index)[ev],
                }
            )
        )
    return pd.concat(out)


c3 = c3_events(0.10)
print("C3 (10%) 다음 조사일에 차이 절반 이상 되돌아 오름:", rate(c3.back))
print("  (참고) 두 조사일 뒤 되돌아 오름:", rate(c3.back2.dropna()))
print(
    "C3 세일 표기 있는 것:",
    len(c3.sale.dropna()),
    "중 Y 비율",
    round(c3.sale.dropna().astype(float).mean(), 3),
)
print("C3 체인별:", c3.groupby("chain").back.agg(["mean", "size"]).round(3).to_dict("index"))
for gap in (0.05, 0.20):
    print(f"  (참고) {gap:.0%}:", rate(c3_events(gap).back))

# %% [markdown]
# ## 5. C4 가격 인상 유지, C4b 다른 체인 따라 오름

# %%
c4_rows, base_rows = [], []
for c in CHAINS:
    p0, p, p1 = prev[c], full[c], nxt[c]
    others = [d for d in CHAINS if d != c]
    # 다른 체인 하나라도 다음 두 조사일 안에 t 대비 5% 이상 오름
    follow = pd.concat(
        [(nxt[d] >= 1.05 * full[d]) | (nxt2[d] >= 1.05 * full[d]) for d in others], axis=1
    ).any(axis=1)
    can_follow = pd.concat(
        [full[d].notna() & (nxt[d].notna() | nxt2[d].notna()) for d in others], axis=1
    ).any(axis=1)
    rise = p0.notna() & p.notna() & (p >= 1.05 * p0)
    c4_rows.append(pd.DataFrame({"chain": c, "kept": (p1 >= 1.025 * p0)[rise & p1.notna()]}))
    base_rows.append(
        pd.DataFrame({"rise": rise[p.notna() & can_follow], "follow": follow[p.notna() & can_follow]})
    )
c4 = pd.concat(c4_rows)
base = pd.concat(base_rows)
print("C4 5% 인상 다음 조사일에도 유지:", rate(c4.kept))
print("C4 체인별:", c4.groupby("chain").kept.agg(["mean", "size"]).round(3).to_dict("index"))
r_event, r_all = base.follow[base.rise].mean(), base.follow.mean()
print(
    f"C4b 다른 체인 따라 오름: 인상 뒤 {r_event:.3f} (n={base.rise.sum():,}), "
    f"전체 {r_all:.3f} (n={len(base):,}), 배수 {r_event / r_all:.2f}"
)

# %% [markdown]
# ## 6. C5 가공식품·생활용품 품목의 6개월 방향 (통계청 품목 지수와 대조)
#
# AN-0004와 같은 방법으로 품목 지수를 만든다. 6개월 변화가 정확히 0인 창은 방향이 없어서 빼고 수를 적는다.

# %%
kosis = pd.DataFrame(json.loads((EXTERNAL / "kosis/DT_1J22001_202410_202610.json").read_text()))
kosis["month"] = pd.PeriodIndex(kosis.PRD_DE, freq="M")
cpi = kosis.pivot_table(index="month", columns="C2_NM", values="DT", aggfunc="first").astype(float)
cpi = cpi.loc["2024-11":"2026-10"]
ALIASES = {
    "계란": "달걀", "쌀(백미)": "쌀", "커피믹스": "커피", "컵라면": "라면", "포기김치": "김치",
    "콜라": "탄산음료", "사이다": "탄산음료", "세탁세제(액체형)": "세탁세제",
    "세탁세제(가루형)": "세탁세제", "주방세제": "부엌용세제", "대파": "파", "쪽파": "파",
    "햄": "햄및베이컨", "베이컨": "햄및베이컨", "빙과류": "아이스크림", "참치캔": "수산물통조림",
}  # fmt: skip
hist["cpi_item"] = hist.cls.map(lambda n: ALIASES.get(n, n))
hist.loc[~hist.cpi_item.isin(cpi.columns), "cpi_item"] = np.nan
fresh = set(hist.loc[hist.goodId.map(products.goodSmlclsCode).str.startswith("0301"), "cpi_item"].dropna())
monthly = (
    hist.dropna(subset=["cpi_item"])
    .assign(month=lambda d: d.date.dt.to_period("M"))
    .groupby(["cpi_item", "entpId", "goodId", "month"])
    .price.mean()
)


def jevons(s: pd.Series) -> pd.Series:
    wide = s.unstack("month")
    months = wide.columns.sort_values()
    level = [100.0]
    for a, b in zip(months[:-1], months[1:], strict=False):
        both = wide[[a, b]].dropna()
        level.append(level[-1] * float(np.exp(np.log(both[b] / both[a]).mean())) if len(both) else np.nan)
    return pd.Series(level, index=months)


cg = monthly.groupby(level="cpi_item").apply(lambda s: jevons(s.droplevel("cpi_item"))).unstack(0)
pairs = monthly.groupby(level="cpi_item").apply(
    lambda s: s.droplevel("cpi_item").index.droplevel("month").nunique()
)
cg = cg.loc["2024-11":"2026-10"]
items = [c for c in cg.columns if c in cpi.columns and pairs[c] >= 3 and cg[c].notna().all()]


def windows(cols: list[str], step: int = 1) -> pd.DataFrame:
    out = []
    months = cg.index
    for i in range(0, len(months) - 6, step):
        a, b = months[i], months[i + 6]
        for c in cols:
            out.append(
                {
                    "item": c,
                    "start": a,
                    "ours": cg.at[b, c] / cg.at[a, c] - 1,
                    "cpi": cpi.at[b, c] / cpi.at[a, c] - 1,
                }
            )
    return pd.DataFrame(out)


for label, cols in (
    ("가공·생활용품", [c for c in items if c not in fresh]),
    ("신선식품", [c for c in items if c in fresh]),
):
    w = windows(cols)
    flat = (w.ours.abs() < 1e-9) | (w.cpi.abs() < 1e-9)
    same = (np.sign(w.ours) == np.sign(w.cpi))[~flat]
    print(
        f"C5 {label} 품목 {len(cols)}개, 겹치는 6개월 창: 방향 같음 {rate(same)}, 변화 0이라 뺀 창 {flat.sum()}"
    )
    w2 = windows(cols, step=6)
    flat2 = (w2.ours.abs() < 1e-9) | (w2.cpi.abs() < 1e-9)
    print(f"   겹치지 않는 창: {rate((np.sign(w2.ours) == np.sign(w2.cpi))[~flat2])}")
    big = ~flat & (w.cpi.abs() >= 0.03)
    print(f"   통계청 변화가 3% 이상인 창만: {rate((np.sign(w.ours) == np.sign(w.cpi))[big])}")
