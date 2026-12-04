from datetime import UTC, datetime, timedelta

from flowdeck.models import RecordIncident
from flowdeck.polite_http import Blocked
from flowdeck.records.alerts import IncidentState, decide, step
from flowdeck.records.review import accept_run
from flowdeck.records.runner import run_records
from flowdeck.records.source import Field, RecordSource

T0 = datetime(2026, 12, 4, 0, 17, tzinfo=UTC)


def signals(passes):
    state, out = IncidentState(), []
    for passed in passes:
        result = step(state, passed)
        out.append(result.signal)
        state = result.state
    return out


def test_step_one_fail_per_incident():
    assert signals([True, False, False, False]) == ["success", "fail", "log", "log"]


def test_step_flapping_stays_in_one_incident():
    # 통과와 격리가 번갈아 나와도 구간은 하나. 연속 통과 3번이 안 되면 닫히지 않는다
    assert signals([False, True, False, True, True, False]) == ["fail"] + ["log"] * 5


def test_step_recovers_after_three_passes():
    assert signals([False, True, True, True, True, False]) == [
        "fail",
        "log",
        "log",
        "success",
        "success",
        "fail",
    ]


def source(n):
    rows = [{"id": f"p{i}"} for i in range(n)]
    return RecordSource(job="test-list", key="id", fields=(Field("id"),), fetch=lambda: rows)


def run_and_decide(session_factory, n, hour):
    now = T0 + timedelta(hours=hour)
    run = run_records(session_factory, source(n), now=lambda: now)
    with session_factory() as session:
        return run, decide(session, session.merge(run), now)


def incidents(session_factory):
    with session_factory() as session:
        return session.query(RecordIncident).order_by(RecordIncident.id).all()


def test_decide_opens_logs_and_recovers(session_factory):
    counts = [10, 10, 10, 7, 10, 7, 10, 10, 10]
    got = [run_and_decide(session_factory, n, h)[1] for h, n in enumerate(counts)]

    assert [d.signal for d in got] == [
        "success",
        "success",
        "success",
        "fail",
        "log",
        "log",
        "log",
        "log",
        "success",
    ]
    assert got[3].headline == "문제 구간 #1 시작: 격리: count"
    assert "연속 통과 2/3" in got[7].headline
    assert got[8].headline == "문제 구간 #1 끝: 3번 연속 통과"
    [incident] = incidents(session_factory)
    assert incident.closed_by == "recovered"


def test_blocked_run_opens_incident(session_factory):
    def fetch():
        raise Blocked(429)

    run = run_records(
        session_factory,
        RecordSource(job="test-list", key="id", fields=(Field("id"),), fetch=fetch),
        now=lambda: T0,
    )
    with session_factory() as session:
        decision = decide(session, session.merge(run), T0)
    assert decision.signal == "fail"
    assert decision.headline == "문제 구간 #1 시작: blocked: 차단 응답 429. 수집을 멈춤"


def test_accept_closes_incident_and_next_pass_is_success(session_factory):
    for h in range(3):
        run_and_decide(session_factory, 10, h)
    run, decision = run_and_decide(session_factory, 7, 3)
    assert decision.signal == "fail"

    with session_factory() as session:
        accept_run(session, run.id, "cli", T0 + timedelta(hours=4))
    [incident] = incidents(session_factory)
    assert incident.closed_by == "accepted"

    _, decision = run_and_decide(session_factory, 7, 5)
    assert decision.signal == "success"
