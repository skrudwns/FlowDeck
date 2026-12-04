from datetime import UTC, datetime, timedelta

import httpx
import pytest

from flowdeck.models import RecordRun
from flowdeck.polite_http import Blocked
from flowdeck.records.checks import check_count, check_required, run_checks
from flowdeck.records.runner import collect_once, latest_passed_run, report, run_records
from flowdeck.records.source import FetchError, Field, RecordSource

FIELDS = (Field("id"), Field("name"), Field("price"), Field("memo", required=False))
T0 = datetime(2026, 12, 4, 0, 17, tzinfo=UTC)


def rows(n, price=1000):
    return [{"id": f"p{i}", "name": f"상품 {i}", "price": price, "memo": None} for i in range(n)]


def source(fetch):
    return RecordSource(job="test-list", key="id", fields=FIELDS, fetch=fetch)


# 건수 점검


def test_count_zero_fails_without_history():
    assert not check_count(0, []).passed


def test_count_not_compared_until_enough_history():
    result = check_count(1, [8, 8])
    assert result.passed
    assert "비교하지 않음" in result.message


def test_count_below_ratio_of_median_fails():
    # 중앙값 8의 80%는 6.4
    assert not check_count(6, [8, 8, 8, 7, 9]).passed
    assert check_count(7, [8, 8, 8, 7, 9]).passed


# 빈 값 점검


def test_required_field_empty_ratio():
    data = rows(10)
    for row in data[:2]:
        row["price"] = None
    results = {r.name: r for r in check_required(data, FIELDS)}
    # 2/10 = 20%는 통과, 기준을 넘어야 걸린다
    assert results["empty:price"].passed
    data[2]["price"] = ""
    results = {r.name: r for r in check_required(data, FIELDS)}
    assert not results["empty:price"].passed


def test_optional_field_not_checked():
    names = [r.name for r in check_required(rows(3), FIELDS)]
    assert "empty:memo" not in names


def test_blank_string_counts_as_empty():
    data = rows(4)
    for row in data:
        row["name"] = "  "
    assert not {r.name: r for r in check_required(data, FIELDS)}["empty:name"].passed


def test_run_checks_on_empty_rows_only_counts():
    assert [r.name for r in run_checks([], FIELDS, [])] == ["count"]


# 실행 한 번 (DB 없이)


def test_collect_once_verdicts():
    assert collect_once(source(lambda: rows(8)), [8, 8, 8]).verdict == "pass"
    assert collect_once(source(lambda: rows(5)), [8, 8, 8]).verdict == "quarantined"
    assert collect_once(source(lambda: rows(8, price=None)), [8, 8, 8]).verdict == "quarantined"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (Blocked(429), "blocked"),
        (httpx.ConnectTimeout("timed out"), "failed"),
        (FetchError("상품 목록 1쪽: HTTP 500"), "failed"),
    ],
)
def test_collect_once_fetch_errors(error, status):
    def fetch():
        raise error

    outcome = collect_once(source(fetch), [])
    assert outcome.status == status
    assert outcome.verdict is None
    assert outcome.rows == []


# DB에 남기기


def run_at(session_factory, fetch, minutes=0):
    return run_records(session_factory, source(fetch), now=lambda: T0 + timedelta(hours=minutes))


def test_run_records_saves_rows_and_checks(session_factory):
    run = run_at(session_factory, lambda: rows(3))
    with session_factory() as session:
        saved = session.get(RecordRun, run.id)
        assert saved.status == "done"
        assert saved.verdict == "pass"
        assert saved.record_count == 3
        assert [r.key for r in saved.records] == ["p0", "p1", "p2"]
        assert saved.records[0].data == {"id": "p0", "name": "상품 0", "price": 1000, "memo": None}
        assert saved.checks[0]["name"] == "count"


def test_quarantined_run_is_skipped_by_latest_passed(session_factory):
    passed = [run_at(session_factory, lambda: rows(8), minutes=h) for h in range(3)]
    quarantined = run_at(session_factory, lambda: rows(5), minutes=3)
    assert quarantined.verdict == "quarantined"
    # 레코드는 원인을 보려고 남긴다
    assert quarantined.record_count == 5

    with session_factory() as session:
        assert latest_passed_run(session, "test-list").id == passed[-1].id


def test_quarantined_runs_do_not_lower_the_count_baseline(session_factory):
    for h in range(3):
        run_at(session_factory, lambda: rows(8), minutes=h)
    for h in range(3, 8):
        assert run_at(session_factory, lambda: rows(5), minutes=h).verdict == "quarantined"


def test_blocked_run_has_no_verdict(session_factory):
    def fetch():
        raise Blocked(403)

    run = run_at(session_factory, fetch)
    assert run.status == "blocked"
    assert run.verdict is None
    assert not report(run).ok


def test_unexpected_error_closes_run(session_factory):
    def fetch():
        raise ValueError("파서 버그")

    with pytest.raises(ValueError):
        run_at(session_factory, fetch)
    with session_factory() as session:
        run = session.query(RecordRun).one()
        assert run.status == "failed"
        assert "파서 버그" in run.error_message
        assert run.finished_at is not None


def test_report_lists_failed_checks(session_factory):
    for h in range(3):
        run_at(session_factory, lambda: rows(8), minutes=h)
    run = run_at(session_factory, lambda: rows(8, price=None), minutes=3)
    result = report(run)
    assert not result.ok
    assert "empty:price 걸림" in result.summary
    assert "격리" in result.summary
