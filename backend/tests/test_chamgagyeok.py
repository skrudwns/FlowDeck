from datetime import date

import httpx
import pytest

from flowdeck.chamgagyeok.client import ChamgagyeokClient, parse_rows
from flowdeck.chamgagyeok.records import STORES, chamgagyeok_source, recent_survey_dates
from flowdeck.records.runner import collect_once
from flowdeck.records.source import FetchError


def xml(items: list[dict[str, str]], tag: str = "item") -> str:
    body = "".join(
        f"<{tag}>" + "".join(f"<{k}>{v}</{k}>" for k, v in item.items()) + f"</{tag}>"
        for item in items
    )
    return f'<?xml version="1.0" encoding="UTF-8"?><response><result>{body}</result></response>'


# 조사일: 2026-11-20, 2026-12-04 (금요일). 그 사이 11-27은 비어 있다
SURVEYS = {"20261120", "20261204"}


def handler(request: httpx.Request) -> httpx.Response:
    endpoint = request.url.path.rsplit("/", 1)[-1]
    params = request.url.params
    if endpoint == "getProductInfoSvc.do":
        return httpx.Response(
            200,
            text=xml([{"goodId": "1", "goodName": "라면(5입)", "goodSmlclsCode": "030202001"}]),
        )
    if endpoint == "getStandardInfoSvc.do":
        return httpx.Response(200, text=xml([{"code": "030202001", "codeName": "라면"}]))
    day = params["goodInspectDay"]
    if day not in SURVEYS:
        return httpx.Response(200, text='<?xml version="1.0"?><response><result/></response>')
    if "goodId" in params:
        return httpx.Response(200, text=xml([{"goodId": "35", "goodPrice": "2000"}]))
    price = "3980" if params["entpId"] != "707" else ""
    item = {"goodInspectDay": day, "entpId": params["entpId"], "goodId": "1", "goodPrice": price}
    return httpx.Response(200, text=xml([item | {"goodDcYn": "Y"}]))


def make_client() -> ChamgagyeokClient:
    return ChamgagyeokClient("key", delay_seconds=0, transport=httpx.MockTransport(handler))


def test_parse_rows_and_errors():
    assert parse_rows(xml([{"a": "1"}])) == [{"a": "1"}]
    assert parse_rows('<?xml version="1.0"?><response></response>') == []
    error = "<response><resultCode>30</resultCode><resultMsg>KEY ERROR</resultMsg></response>"
    with pytest.raises(FetchError, match="30"):
        parse_rows(error)
    with pytest.raises(FetchError, match="XML"):
        parse_rows("SERVICE ERROR")


def test_finds_recent_survey_dates_skipping_empty_weeks():
    # 12-09(수)에서 금요일 12-04부터 거꾸로 찾는다
    assert recent_survey_dates(make_client(), date(2026, 12, 9)) == ["20261120", "20261204"]
    assert recent_survey_dates(make_client(), date(2026, 12, 9), count=1) == ["20261204"]


def test_collects_rows_for_every_store_and_date():
    client = make_client()
    outcome = collect_once(chamgagyeok_source(client, lambda: date(2026, 12, 9)), [])
    assert outcome.status == "done"
    assert len(outcome.rows) == 2 * len(STORES)
    row = outcome.rows[0]
    assert row["date"] == "2026-11-20"
    assert row["name"] == "라면(5입)" and row["category"] == "라면"
    assert row["price"] == 3980 and row["sale"] == "Y"
    # 가격이 빈 점포(이마트 707)는 None으로 남고 점검이 빈 값 비율을 본다
    assert sum(r["price"] is None for r in outcome.rows) == 2
    assert outcome.verdict == "pass"  # 24행 중 2행 빈 값은 20% 아래


def test_http_error_fails_run():
    client = ChamgagyeokClient(
        "key", delay_seconds=0, transport=httpx.MockTransport(lambda r: httpx.Response(500))
    )
    outcome = collect_once(chamgagyeok_source(client, lambda: date(2026, 12, 9)), [])
    assert outcome.status == "failed"
    assert "HTTP 500" in outcome.error_message


def test_call_cap():
    client = ChamgagyeokClient(
        "key", delay_seconds=0, transport=httpx.MockTransport(handler), max_calls=2
    )
    with pytest.raises(FetchError, match="상한"):
        recent_survey_dates(client, date(2026, 12, 9), count=2)


def test_retries_truncated_response():
    replies = iter(['<?xml version="1.0"?><response><result><item><a>1', xml([{"a": "1"}])])
    client = ChamgagyeokClient(
        "key",
        delay_seconds=0,
        retry_wait=0,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=next(replies))),
    )
    assert client.rows("getProductInfoSvc.do") == [{"a": "1"}]


def test_gives_up_after_retries():
    client = ChamgagyeokClient(
        "key",
        delay_seconds=0,
        retry_wait=0,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<response><result>")),
    )
    with pytest.raises(FetchError, match="3번 받아도"):
        client.rows("getProductInfoSvc.do")
