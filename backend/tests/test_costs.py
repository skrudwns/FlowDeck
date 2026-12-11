import io
import logging
from datetime import UTC, date, datetime

import httpx
import openpyxl
import pytest

from flowdeck.costs import ecos, store, worldbank
from flowdeck.costs.records import ecos_source, months_back, worldbank_source
from flowdeck.models import CostSeries
from flowdeck.records.runner import run_records
from flowdeck.records.source import FetchError

T0 = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)
LINK = (
    "https://thedocs.worldbank.org/en/doc/abc-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
)


def pink_sheet(rows):
    """World Bank 월별 가격 파일과 같은 모양: 제목 네 줄, 이름 줄, 단위 줄, 월별 값."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Monthly Prices"
    for line in ("World Bank Commodity Price Data (The Pink Sheet)", "monthly prices", "(n)", "Up"):
        ws.append([line])
    ws.append([None, "Sugar, world", "Wheat, US HRW", "Palm oil"])
    ws.append([None, "($/kg)", "($/mt)", "($/mt)"])
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


ROWS = [
    ["2024M11", 0.45, 250.0, 1100.0],
    ["2026M10", 0.40, 240.5, "…"],
    ["2026M11", 0.41, 241.0, 1050.0],
]


def test_months_back():
    assert months_back(date(2026, 12, 11), 24) == date(2024, 12, 1)
    assert months_back(date(2026, 1, 5), 1) == date(2025, 12, 1)


def test_parse_monthly():
    rows = worldbank.parse_monthly(pink_sheet(ROWS), since=date(2026, 1, 1))
    assert len(rows) == 6  # 2024M11은 since 전이라 뺀다
    sugar = next(r for r in rows if r["series"] == "Sugar, world" and r["period"] == "2026-11")
    assert sugar["value"] == 0.41 and sugar["unit"] == "$/kg"
    palm = next(r for r in rows if r["series"] == "Palm oil" and r["period"] == "2026-10")
    assert palm["value"] is None  # "…"는 자료 없음
    with pytest.raises(FetchError):
        worldbank.parse_monthly(b"not a workbook", since=date(2026, 1, 1))


def test_find_link():
    assert worldbank.find_link(f'<a href="{LINK}">Monthly</a>') == LINK
    with pytest.raises(FetchError):
        worldbank.find_link("<html></html>")


def worldbank_transport(content):
    def handler(request):
        if request.url.host == "www.worldbank.org":
            return httpx.Response(200, text=f'<a href="{LINK}">x</a>')
        assert str(request.url) == LINK
        return httpx.Response(200, content=content)

    return httpx.MockTransport(handler)


def test_worldbank_run_then_sync(session_factory):
    source = worldbank_source(lambda: date(2026, 12, 11), worldbank_transport(pink_sheet(ROWS)))
    run = run_records(session_factory, source, now=lambda: T0)
    assert run.verdict == "pass" and run.record_count == 6
    with session_factory() as session:
        assert store.sync_run(session, session.get(type(run), run.id)) == 5
        sugar = session.get(CostSeries, ("worldbank", "Sugar, world", date(2026, 11, 1)))
        assert sugar.value == 0.41 and sugar.origin == "run"
    # 값을 고쳐 올리면 나중 값으로 바꾼다
    fixed = [r[:] for r in ROWS]
    fixed[2][1] = 0.42
    source = worldbank_source(lambda: date(2026, 12, 11), worldbank_transport(pink_sheet(fixed)))
    run = run_records(session_factory, source, now=lambda: T0)
    with session_factory() as session:
        store.sync_run(session, session.get(type(run), run.id))
        assert (
            session.get(CostSeries, ("worldbank", "Sugar, world", date(2026, 11, 1))).value == 0.42
        )
        assert session.query(CostSeries).count() == 5
        assert "worldbank: 계열 3개" in store.summary(session)


def ecos_item(table, code1, name1, time, value, code2=None, name2=None):
    return {
        "STAT_CODE": table,
        "ITEM_CODE1": code1,
        "ITEM_NAME1": name1,
        "ITEM_CODE2": code2,
        "ITEM_NAME2": name2,
        "UNIT_NAME": "2020=100",
        "TIME": time,
        "DATA_VALUE": value,
    }


def test_ecos_rows_keep_one_basis():
    items = [
        ecos_item("401Y015", "101111AA", "곡류", "202610", "150.1", "W", "원화기준"),
        ecos_item("401Y015", "101111AA", "곡류", "202610", "120.0", "C", "계약통화기준"),
        ecos_item("901Y009", "A", "식료품 및 비주류음료", "202611", "128.75"),
        ecos_item("901Y009", "A01", "식료품", "202611", ""),
    ]
    rows = ecos.to_rows("401Y015", items[:2]) + ecos.to_rows("901Y009", items[2:])
    assert [r["series"] for r in rows] == ["401Y015:101111AA/W", "901Y009:A", "901Y009:A01"]
    assert rows[0]["name"] == "수입물가지수(기본분류) / 곡류 / 원화기준"
    assert rows[1]["period"] == "2026-11" and rows[1]["value"] == 128.75
    assert rows[2]["value"] is None


def test_ecos_client_pages_and_errors():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        parts = request.url.path.split("/")
        first, table = int(parts[6]), parts[8]
        if table == "404Y014":
            return httpx.Response(200, json={"RESULT": {"CODE": "INFO-200", "MESSAGE": "없음"}})
        if table == "731Y004":
            return httpx.Response(200, json={"RESULT": {"CODE": "ERROR-100", "MESSAGE": "키"}})
        rows = [ecos_item(table, f"I{first + i}", "항목", "202611", "1") for i in range(2)]
        return httpx.Response(
            200,
            json={"StatisticSearch": {"list_total_count": 3, "row": rows[: 3 - first + 1]}},
        )

    client = ecos.EcosClient("key", transport=httpx.MockTransport(handler), delay_seconds=0)
    assert len(client.table_rows("901Y009", "202609", "202611")) == 3
    assert client.table_rows("404Y014", "202609", "202611") == []
    with pytest.raises(FetchError, match="ERROR-100"):
        client.table_rows("731Y004", "202609", "202611")
    assert "/StatisticSearch/key/json/kr/1/10000/901Y009/M/202609/202611" in calls[0]


def test_ecos_client_retries_timeouts_and_server_errors():
    # 시간 초과 한 번, 503 한 번 뒤 성공하면 세 번째에 받는다. 요청 수는 한 쪽으로 센다
    attempts = []

    def flaky(request):
        attempts.append(1)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("느림", request=request)
        if len(attempts) == 2:
            return httpx.Response(503)
        row = ecos_item("901Y009", "I1", "항목", "202611", "1")
        return httpx.Response(200, json={"StatisticSearch": {"list_total_count": 1, "row": [row]}})

    client = ecos.EcosClient(
        "key", transport=httpx.MockTransport(flaky), delay_seconds=0, retry_waits=(0, 0)
    )
    assert len(client.table_rows("901Y009", "202609", "202611")) == 1
    assert len(attempts) == 3 and client.calls == 1

    # 다시 보내도 계속 실패하면 몇 번 시도했는지 적어 멈춘다
    def down(request):
        raise httpx.ConnectError("끊김", request=request)

    client = ecos.EcosClient(
        "key", transport=httpx.MockTransport(down), delay_seconds=0, retry_waits=(0, 0)
    )
    with pytest.raises(FetchError, match="3번 시도"):
        client.table_rows("901Y009", "202609", "202611")


def test_ecos_source_fetches_every_table():
    seen = []

    def handler(request):
        table = request.url.path.split("/")[8]
        seen.append(table)
        row = ecos_item(table, "X", "항목", "202611", "2.5")
        return httpx.Response(200, json={"StatisticSearch": {"list_total_count": 1, "row": [row]}})

    client = ecos.EcosClient("key", transport=httpx.MockTransport(handler), delay_seconds=0)
    rows = ecos_source(client, lambda: date(2026, 12, 11)).fetch()
    assert seen == list(ecos.TABLES)
    # 환율은 둘째 항목이 월평균(0000100)인 것만 남기므로 둘째 항목이 없는 X는 빠진다
    assert {r["series"].split(":")[0] for r in rows} == {"901Y009", "404Y014"}


def test_request_urls_are_not_logged(caplog):
    # 인증키가 든 요청 주소가 INFO 로그로 나가지 않는다
    from flowdeck.cli import configure_logging

    configure_logging()
    client = ecos.EcosClient(
        "SECRETKEY",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"RESULT": {"CODE": "INFO-200"}})
        ),
        delay_seconds=0,
    )
    with caplog.at_level(logging.INFO):
        client.table_rows("901Y009", "202609", "202611")
    assert "SECRETKEY" not in caplog.text
