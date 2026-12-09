from datetime import UTC, datetime

from flowdeck import cli
from flowdeck.chamgagyeok.records import CHAINS, JOB
from flowdeck.records.runner import run_records
from flowdeck.records.source import Field, RecordSource

T0 = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)


def price_rows():
    rows = []
    for day in ("2026-11-20", "2026-12-04"):
        for i, chain in enumerate(CHAINS[:3]):
            rows.append(
                {
                    "id": f"{day}:{i}:1",
                    "date": day,
                    "chain": chain,
                    "good_id": "1",
                    "name": "라면(5입)",
                    "price": 1000 + 100 * i,
                }
            )
    return rows


def store(session_factory):
    source = RecordSource(
        job=JOB,
        key="id",
        fields=(Field("date"), Field("chain"), Field("good_id"), Field("price")),
        fetch=price_rows,
    )
    return run_records(session_factory, source, now=lambda: T0)


def test_brief_writes_markdown_and_csv(session_factory, tmp_path):
    store(session_factory)
    out, table = tmp_path / "brief.md", tmp_path / "brief.csv"
    assert cli._brief(session_factory, out, table, ["라면"], []) == 0
    text = out.read_text(encoding="utf-8")
    assert "2026-12-04 조사" in text
    assert f"| 라면(5입) | {CHAINS[0]} (확인됨) | 1,000원 |" in text
    assert table.read_text(encoding="utf-8").startswith("good_id,")


def test_brief_without_run(session_factory, tmp_path):
    assert cli._brief(session_factory, tmp_path / "b.md", None, [], []) == 1


def test_latest_survey_date(session_factory):
    store(session_factory)
    with session_factory() as session:
        assert cli._latest_survey_date(session, JOB) == "2026-12-04"
        assert cli._latest_survey_date(session, "other") is None
