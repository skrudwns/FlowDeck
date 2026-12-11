# %% [markdown]
# # AN-0015: 처음 보는 과거 자료 받기
#
# 기록: docs/analysis/0015-blind-holdout.md 규칙 절의 "자료"를 그대로 따른다.
#
# 1. 2024-10-31부터 2021-01-01까지 금요일마다 상품 35(꽃소금) 응답을 받아 조사일을 찾고,
#    응답에 나온 점포를 센다. 가격은 보지 않는다.
# 2. 체인마다 후보 점포(지금 점포 목록에서 이름에 체인 이름이 들어가고 점포 유형이 지금 점포와 같은
#    곳, '프리미엄' 점포 제외) 중 조사일에 가장 많이 나온 2곳을 고른다. 같으면 점포 번호가 작은 곳.
# 3. 조사일마다 고른 점포 12곳의 가격을 받아 data/an0015_obs.parquet에 쓴다(커밋하지 않음).
#
# 원 응답은 chamgagyeok_api가 data/external/chamgagyeok/api/에 캐시한다. 하루 요청 한도에 닿으면
# 멈추고, 다음 날 다시 돌리면 캐시에서 이어 간다.

# %%
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from chamgagyeok_api import QuotaReached, fetch, rows

from flowdeck.chamgagyeok.records import STORES

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "an0015_obs.parquet"
STORE_OUT = HERE / "data" / "an0015_stores.json"
SINCE, UNTIL = date(2021, 1, 1), date(2024, 10, 31)
PROBE_GOOD = "35"
PER_CHAIN = 2
# 체인 이름이 들어가도 다른 형태의 점포 (가격대가 다를 수 있다)
EXCLUDE = ("프리미엄",)

# %% 1. 조사일과 점포 출현

fridays = []
day = UNTIL - timedelta(days=(UNTIL.weekday() - 4) % 7)
while day >= SINCE:
    fridays.append(day.strftime("%Y%m%d"))
    day -= timedelta(weeks=1)

survey_dates, seen = [], Counter()
try:
    for d in fridays:
        probe = rows(fetch("getProductPriceInfoSvc", goodInspectDay=d, goodId=PROBE_GOOD))
        if probe:
            survey_dates.append(d)
            seen.update({r["entpId"] for r in probe})
except QuotaReached as e:
    raise SystemExit(f"하루 요청 한도에 닿음({e}). 내일 다시 돌리면 이어서 한다") from e
survey_dates.sort()
print(
    f"금요일 {len(fridays)}개 중 조사일 {len(survey_dates)}개: "
    f"{survey_dates[0]} ~ {survey_dates[-1]}"
)

# %% 2. 점포 고르기 (가격을 보지 않고 출현 횟수만)

stores = {s["entpId"]: s for s in rows(fetch("getStoreInfoSvc.do"))}
chosen: dict[str, str] = {}
for chain in dict.fromkeys(STORES.values()):
    types = {stores[e]["entpTypeCode"] for e, c in STORES.items() if c == chain}
    candidates = [
        e
        for e, s in stores.items()
        if chain in s["entpName"]
        and s["entpTypeCode"] in types
        and not any(x in s["entpName"] for x in EXCLUDE)
    ]
    ranked = sorted(candidates, key=lambda e: (-seen[e], int(e)))[:PER_CHAIN]
    for e in ranked:
        chosen[e] = chain
        print(f"{chain}: {stores[e]['entpName']}({e}) 조사일 {seen[e]}개에 나옴")
STORE_OUT.write_text(
    json.dumps(
        {
            e: {"chain": c, "name": stores[e]["entpName"], "dates": seen[e]}
            for e, c in chosen.items()
        },
        ensure_ascii=False,
        indent=1,
    )
)

# %% 3. 가격 받기

records = []
try:
    for d in survey_dates:
        for e, chain in chosen.items():
            for r in rows(fetch("getProductPriceInfoSvc", goodInspectDay=d, entpId=e)):
                records.append(
                    {
                        "survey_date": pd.Timestamp(d),
                        "chain": chain,
                        "store_id": e,
                        "good_id": r.get("goodId"),
                        "price": pd.to_numeric(r.get("goodPrice"), errors="coerce"),
                        "sale": r.get("goodDcYn") or None,
                    }
                )
except QuotaReached as e:
    raise SystemExit(f"하루 요청 한도에 닿음({e}). 내일 다시 돌리면 이어서 한다") from e

obs = pd.DataFrame(records).dropna(subset=["good_id", "price"])
obs.to_parquet(OUT, index=False)
print(
    f"{len(obs):,}행, 조사일 {obs.survey_date.nunique()}개, "
    f"상품 {obs.good_id.nunique()}개 → {OUT.name}"
)
print(obs.groupby("chain").agg(점포=("store_id", "nunique"), 조사일=("survey_date", "nunique")))
