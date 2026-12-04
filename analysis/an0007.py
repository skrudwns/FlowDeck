"""AN-0007: 문제 구간 알림(backend/src/flowdeck/records/alerts.py)과 기준 다시 잡기(accept)로
메일이 몇 통으로 주는지, AN-0006과 같은 데이터에 돌려 본다.

uv run python export.py   # 다나와 데이터 (data/에 저장, 커밋하지 않음)
uv run python an0007.py
"""

# %%
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd
from fastapi.testclient import TestClient
from mock_shop.app import create_app
from mock_shop.layout import changes_at
from mock_shop.pricing import KST

from flowdeck.mockshop.client import MockShopClient
from flowdeck.mockshop.records import mockshop_list_source
from flowdeck.records.alerts import IncidentState, step
from flowdeck.records.checks import HISTORY_RUNS, check_count
from flowdeck.records.runner import collect_once

pd.set_option("display.width", 140)


@dataclass
class Mail:
    down: int = 0
    up: int = 0


def mails_per_run(passed: list[bool]) -> Mail:
    """1단계: 실행마다 통과면 성공, 아니면 /fail. 체크 상태가 바뀔 때 메일."""
    mail, down = Mail(), False
    for ok in passed:
        if not ok and not down:
            mail.down += 1
        if ok and down:
            mail.up += 1
        down = not ok
    return mail


def mails_per_incident(passed: list[bool]) -> Mail:
    """2단계: alerts.step 규칙. /log는 상태를 바꾸지 않는다."""
    mail, state = Mail(), IncidentState()
    for ok in passed:
        result = step(state, ok)
        if result.event == "opened":
            mail.down += 1
        if result.event == "recovered":
            mail.up += 1
        state = result.state
    return mail


# %% [1] 연습 쇼핑몰 12주: 구조 변경 구간마다 메일이 한 통씩 오는가
START = datetime(2026, 9, 7, tzinfo=KST)
HOURS = [START + timedelta(hours=h) for h in range(24 * 7 * 12)]
clock = {"now": HOURS[0]}
http = TestClient(create_app(now=lambda: clock["now"], layout_changes=True), base_url="http://shop")
source = mockshop_list_source(MockShopClient("http://shop", http=http, delay_seconds=0))

history: deque[int] = deque(maxlen=HISTORY_RUNS)
shop_passed, shop_changed = [], []
for at in HOURS:
    clock["now"] = at
    outcome = collect_once(source, list(history))
    ok = outcome.verdict == "pass"
    if ok:
        history.appendleft(len(outcome.rows))
    shop_passed.append(ok)
    shop_changed.append(bool(changes_at(at)))

episodes = sum(1 for i, c in enumerate(shop_changed) if c and (i == 0 or not shop_changed[i - 1]))
print(f"연습 쇼핑몰 {len(HOURS)}시간: 통과 못 한 시간 {shop_passed.count(False)}, 구조 변경 구간 {episodes}")
print(f"  실행마다 신호: {mails_per_run(shop_passed)}")
print(f"  문제 구간 단위: {mails_per_incident(shop_passed)}")


# %% [2] 다나와 판매처 행 수: 상품 하나를 작업 하나로 보고 메일 수를 센다
def simulate(counts: list[int], accept_after: int | None) -> tuple[list[bool], int]:
    """건수 점검만 돌린다. accept_after: 구간이 열리고 그 실행 수만큼 지나면 사람이 마지막 격리
    실행을 받아들인다(0건이면 받아들이지 않음). 받아들이면 그 실행부터 기준을 다시 잡는다.
    돌려주는 것: 실행별 통과 여부, 받아들인 횟수."""
    passed: list[bool] = []
    past: deque[int] = deque(maxlen=HISTORY_RUNS)
    state, opened_for, accepts = IncidentState(), 0, 0
    for count in counts:
        ok = check_count(count, list(past)).passed
        if (
            accept_after is not None
            and state.open
            and opened_for >= accept_after
            and not ok
            and count > 0
        ):
            # 이 실행을 받아들임: 통과로 치고 기준을 이 실행부터
            ok, accepts, state, opened_for = True, accepts + 1, IncidentState(), 0
            past = deque([count], maxlen=HISTORY_RUNS)
            passed.append(ok)
            continue
        if ok:
            past.appendleft(count)
        result = step(state, ok)
        state = result.state
        opened_for = opened_for + 1 if state.open else 0
        passed.append(ok)
    return passed, accepts


snapshots = pd.read_parquet("data/snapshots.parquet")
sellers = pd.read_parquet("data/sellers.parquet")
danawa = snapshots[(snapshots.source == "danawa") & (snapshots.status == "ok")].copy()
danawa["rows"] = danawa.snapshot_id.map(sellers.groupby("snapshot_id").size()).fillna(0)
danawa["rows"] = danawa.rows.astype(int)
danawa = danawa.sort_values(["product_id", "collected_at"])

table = []
for pid, group in danawa.groupby("source_product_id"):
    counts = group.rows.tolist()
    passed, _ = simulate(counts, None)
    per_run, per_incident = mails_per_run(passed), mails_per_incident(passed)
    accepted_passed, accepts = simulate(counts, 12)
    with_accept = mails_per_incident(accepted_passed)
    table.append(
        {
            "product": pid,
            "runs": len(counts),
            "not_passed": passed.count(False),
            "per_run_down": per_run.down,
            "per_run_up": per_run.up,
            "incident_down": per_incident.down,
            "incident_up": per_incident.up,
            "accept12_not_passed": accepted_passed.count(False),
            "accept12_down": with_accept.down,
            "accept12_up": with_accept.up,
            "accepts": accepts,
        }
    )
result = pd.DataFrame(table)
print(f"\n다나와 상품 {len(result)}개, 스냅샷 {result.runs.sum():,}개")
print(result[result.not_passed > 0].to_string(index=False))
print("\n합계:")
print(result.drop(columns="product").sum().to_string())
