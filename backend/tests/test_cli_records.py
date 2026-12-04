from datetime import UTC, datetime, timedelta

from flowdeck import cli
from flowdeck.records.runner import run_records
from flowdeck.records.source import Field, RecordSource

T0 = datetime(2026, 12, 4, 0, 17, tzinfo=UTC)


def source(n, price=1000):
    rows = [{"id": f"p{i}", "price": price} for i in range(n)]
    return RecordSource(
        job="test-list", key="id", fields=(Field("id"), Field("price")), fetch=lambda: rows
    )


def test_collect_sends_signals_per_incident(session_factory, monkeypatch):
    signals = []
    monkeypatch.setattr(cli, "_records_ping_url", lambda: "https://hc.example/records")
    monkeypatch.setattr(
        cli, "send_signal", lambda url, signal, body: signals.append((signal, body)) or True
    )

    assert cli._records_collect(session_factory, source(3), "manual") == 0
    assert cli._records_collect(session_factory, source(3, price=None), "manual") == 1
    assert cli._records_collect(session_factory, source(3, price=None), "manual") == 1
    assert [signal for signal, _ in signals] == ["success", "fail", "log"]
    assert signals[1][1].startswith("문제 구간 #1 시작: 격리: empty:price")
    assert "empty:price 걸림" in signals[1][1]


def test_show_prints_latest_passed_run(session_factory, capsys):
    for h, price in enumerate([1000, 1000, 1000, None]):
        run_records(session_factory, source(2, price), now=lambda h=h: T0 + timedelta(hours=h))

    assert cli._records_show(session_factory, "test-list") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("test-list: run 3,")
    assert out[1:] == ['{"id": "p0", "price": 1000}', '{"id": "p1", "price": 1000}']


def test_show_without_passed_run(session_factory):
    assert cli._records_show(session_factory, "test-list") == 1


def test_accept_command(session_factory, capsys):
    for h in range(3):
        run_records(session_factory, source(10), now=lambda h=h: T0 + timedelta(hours=h))
    run = run_records(session_factory, source(7), now=lambda: T0 + timedelta(hours=3))

    assert cli._records_accept(session_factory, run.id) == 0
    assert "7건부터 건수 기준" in capsys.readouterr().out
    assert cli._records_accept(session_factory, run.id) == 1
