"""AN-0006: 레코드 작업 데이터 점검(backend/src/flowdeck/records/checks.py)을 연습 쇼핑몰
구조 변경 정답과 다나와 판매처 행 수에 돌려 본다.

uv run python export.py   # 다나와 데이터 (data/에 저장, 커밋하지 않음)
uv run python an0006.py
"""

# %%
from collections import Counter, deque
from datetime import datetime, timedelta

import pandas as pd
from fastapi.testclient import TestClient
from mock_shop.app import create_app
from mock_shop.layout import RATE_LIMITED, changes_at
from mock_shop.pricing import KST

import flowdeck.records.checks as checks
from flowdeck.mockshop.client import MockShopClient
from flowdeck.mockshop.records import mockshop_list_source
from flowdeck.records.runner import collect_once

pd.set_option("display.width", 140)

# %% [1] 연습 쇼핑몰: 12주 매시 레코드 작업을 돌리고 구조 변경 정답과 비교
START = datetime(2026, 9, 7, tzinfo=KST)
HOURS = [START + timedelta(hours=h) for h in range(24 * 7 * 12)]

clock = {"now": HOURS[0]}
http = TestClient(create_app(now=lambda: clock["now"], layout_changes=True), base_url="http://shop")
source = mockshop_list_source(MockShopClient("http://shop", http=http, delay_seconds=0))


def expected(changes: tuple[str, ...]) -> str:
    if RATE_LIMITED in changes:
        return "blocked"
    return "quarantined" if changes else "pass"


history: deque[int] = deque(maxlen=checks.HISTORY_RUNS)
rows = []
for at in HOURS:
    clock["now"] = at
    outcome = collect_once(source, list(history))
    got = outcome.verdict or outcome.status
    if got == "pass":
        history.appendleft(len(outcome.rows))
    changes = changes_at(at)
    rows.append(
        {
            "at": at,
            "changes": "+".join(changes) or "-",
            "expected": expected(changes),
            "got": got,
            "records": len(outcome.rows),
            "failed_checks": ",".join(c.name for c in outcome.checks if not c.passed) or "-",
        }
    )
shop = pd.DataFrame(rows)

print(f"{len(shop)}시간, {HOURS[0]:%Y-%m-%d} ~ {HOURS[-1]:%Y-%m-%d} (한국 시간)")
print(pd.crosstab(shop.expected, shop.got, margins=True))
print()
print(
    shop[shop.changes != "-"]
    .groupby("changes")
    .agg(
        hours=("got", "size"),
        caught=("got", lambda g: (g != "pass").sum()),
        records=("records", "median"),
        failed_checks=("failed_checks", lambda c: Counter(c).most_common(1)[0][0]),
    )
)

# %% [2] 다나와: 상품별 판매처 행 수에 건수 점검을 돌려 평소 흔들림에 몇 번 걸리나
snapshots = pd.read_parquet("data/snapshots.parquet")
sellers = pd.read_parquet("data/sellers.parquet")
danawa = snapshots[(snapshots.source == "danawa") & (snapshots.status == "ok")].copy()
danawa["rows"] = danawa.snapshot_id.map(sellers.groupby("snapshot_id").size()).fillna(0)
danawa["rows"] = danawa.rows.astype(int)
# TS-0005: 판매처 목록을 못 읽은 스냅샷. 레코드 작업이었다면 0건으로 들어왔을 것
danawa["broken"] = danawa.error_message.fillna("").str.contains("판매처 목록")
# 페이지에 보이는 판매처는 많아야 10곳. 판매처 수가 10 미만이면 행이 적은 게 정상
danawa["expected_rows"] = danawa.offer_count.clip(upper=10)
danawa = danawa.sort_values(["product_id", "collected_at"])

print(
    f"\n다나와 스냅샷 {len(danawa):,}개, 상품 {danawa.product_id.nunique()}개, "
    f"{danawa.collected_at.min():%Y-%m-%d} ~ {danawa.collected_at.max():%Y-%m-%d}"
)
print("판매처 행 수 분포 (판매처 목록을 읽은 스냅샷):")
print(danawa[~danawa.broken].rows.value_counts().sort_index().to_string())


def count_alarms(frame: pd.DataFrame, ratio: float) -> pd.Series:
    """상품마다 시간순으로 건수 점검. 통과한 실행만 기준에 넣는다 (runner와 같은 규칙)."""
    original = checks.MIN_COUNT_RATIO
    checks.MIN_COUNT_RATIO = ratio
    try:
        alarms = {}
        for _, group in frame.groupby("product_id"):
            past: deque[int] = deque(maxlen=checks.HISTORY_RUNS)
            for idx, count in zip(group.index, group.rows, strict=True):
                result = checks.check_count(count, list(past))
                alarms[idx] = not result.passed
                if result.passed:
                    past.appendleft(count)
        return pd.Series(alarms)
    finally:
        checks.MIN_COUNT_RATIO = original


normal = ~danawa.broken
fewer_sellers = normal & (danawa.rows == danawa.expected_rows) & (danawa.rows < 10)
sweep = []
for ratio in (0.5, 0.6, 0.7, 0.8, 0.9):
    alarm = count_alarms(danawa, ratio)
    sweep.append(
        {
            "ratio": ratio,
            "broken_caught": f"{alarm[danawa.broken].sum()}/{danawa.broken.sum()}",
            "normal_alarms": int(alarm[normal].sum()),
            "normal_alarm_rate": round(alarm[normal].mean() * 100, 2),
            "alarms_where_offer_count_explains": int(alarm[fewer_sellers].sum()),
        }
    )
print("\n건수 점검 기준별 (normal = 판매처 목록을 읽은 스냅샷):")
print(pd.DataFrame(sweep).to_string(index=False))

# %% [2-1] 기준 80%에서 걸린 정상 스냅샷의 모양
alarm = count_alarms(danawa, 0.8)
hits = danawa[normal & alarm]
print(f"\n80%에서 걸린 정상 스냅샷 {len(hits)}개")
print("행 수:", hits.rows.value_counts().sort_index().to_dict())
print("판매처 수(offer_count) 10 미만:", int((hits.offer_count < 10).sum()))
print("상품별:", hits.source_product_id.value_counts().to_dict())
by_day = hits.collected_at.dt.tz_convert(KST).dt.date.value_counts().sort_index()
print("날짜별:", {str(k): v for k, v in by_day.items()})
