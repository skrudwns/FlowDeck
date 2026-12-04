from datetime import UTC, datetime, timedelta

import pytest

from flowdeck.control import ControlError
from flowdeck.models import AuditLog
from flowdeck.records.review import accept_run
from flowdeck.records.runner import latest_passed_run, recent_passed_counts, run_records
from flowdeck.records.source import Field, RecordSource

T0 = datetime(2026, 12, 4, 0, 17, tzinfo=UTC)


def source(n):
    rows = [{"id": f"p{i}"} for i in range(n)]
    return RecordSource(job="test-list", key="id", fields=(Field("id"),), fetch=lambda: rows)


def run_at(session_factory, n, hour):
    return run_records(session_factory, source(n), now=lambda: T0 + timedelta(hours=hour))


def accept(session_factory, run_id, hour=100):
    with session_factory() as session:
        return accept_run(session, run_id, "cli", T0 + timedelta(hours=hour))


def test_without_accept_the_baseline_stays_on_old_count(session_factory):
    for h in range(3):
        run_at(session_factory, 10, h)
    # 사이트가 바뀌어 7건이 정상이 됐어도 계속 걸린다
    assert [run_at(session_factory, 7, h).verdict for h in range(3, 8)] == ["quarantined"] * 5


def test_accept_starts_a_new_baseline(session_factory):
    for h in range(3):
        run_at(session_factory, 10, h)
    first = run_at(session_factory, 7, 3)
    assert first.verdict == "quarantined"

    accepted = accept(session_factory, first.id)
    assert accepted.verdict == "accepted"
    with session_factory() as session:
        assert latest_passed_run(session, "test-list").id == first.id
        assert recent_passed_counts(session, "test-list", T0 + timedelta(hours=4)) == [7]

    assert [run_at(session_factory, 7, h).verdict for h in range(4, 9)] == ["pass"] * 5
    # 새 기준(7건)에서 크게 줄면 다시 걸린다
    assert run_at(session_factory, 3, 9).verdict == "quarantined"


def test_accept_is_logged(session_factory):
    for h in range(3):
        run_at(session_factory, 10, h)
    run = run_at(session_factory, 7, 3)
    accept(session_factory, run.id)
    with session_factory() as session:
        entry = session.query(AuditLog).one()
        assert (entry.actor, entry.action, entry.target) == (
            "cli",
            "record_run_accepted",
            f"test-list run {run.id}",
        )
        assert "7건, 걸린 점검: count" in entry.detail


def test_only_quarantined_runs_can_be_accepted(session_factory):
    run = run_at(session_factory, 10, 0)
    with pytest.raises(ControlError, match="격리된 실행만"):
        accept(session_factory, run.id)
    with pytest.raises(ControlError, match="없는 실행"):
        accept(session_factory, 999)
