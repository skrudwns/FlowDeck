from pathlib import Path

import httpx

from flowdeck.mockshop.client import MockShopClient
from flowdeck.mockshop.parser import parse_list_rows
from flowdeck.mockshop.records import fetch_listing, mockshop_list_source
from flowdeck.records.runner import collect_once

# mock-shop이 만든 HTML (uv run mock-shop fixtures). 2026-10-25 14:00 한국 시간 기준
FIXTURES = Path(__file__).parent / "fixtures"
LIST_1 = (FIXTURES / "mockshop_list_1.html").read_text(encoding="utf-8")
LIST_2 = (FIXTURES / "mockshop_list_2.html").read_text(encoding="utf-8")
ROBOTS = "User-agent: *\nDisallow: /admin/\n"


def test_reads_rows_and_next_link():
    rows, has_next = parse_list_rows(LIST_1)
    assert has_next
    assert [r["product_id"] for r in rows] == ["p01", "p02", "p03", "p04", "p05"]
    assert rows[0]["name"] == "무선 이어폰 A100"
    assert isinstance(rows[0]["lowest_price"], int)


def test_changed_structure_gives_empty_values_not_errors():
    # 가격 칸 이름이 바뀌면 행은 그대로, 가격만 빈다
    rows, _ = parse_list_rows(LIST_1.replace("lowest-price", "from-price"))
    assert len(rows) == 5
    assert all(r["lowest_price"] is None for r in rows)
    # 상품 행 이름이 바뀌면 0건
    assert parse_list_rows(LIST_1.replace("product-item", "product-card")) == ([], True)


def make_client(pages):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        status, text = pages[request.url.params["page"]]
        return httpx.Response(status, text=text)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    return MockShopClient(http=http, delay_seconds=0, sleep=lambda _: None)


def test_fetch_listing_walks_pages():
    client = make_client({"1": (200, LIST_1), "2": (200, LIST_2)})
    assert [r["product_id"] for r in fetch_listing(client)] == [f"p0{i}" for i in range(1, 9)]


def test_broken_pagination_is_quarantined_by_count():
    # 다음 페이지 링크 이름이 바뀌면 1쪽(5건)만 읽힌다. 평소 8건의 80% 미만
    client = make_client({"1": (200, LIST_1.replace('class="next"', 'class="more"'))})
    outcome = collect_once(mockshop_list_source(client), [8, 8, 8])
    assert len(outcome.rows) == 5
    assert outcome.verdict == "quarantined"


def test_rate_limited_list_is_blocked():
    client = make_client({"1": (429, "")})
    assert collect_once(mockshop_list_source(client), []).status == "blocked"


def test_server_error_fails_run():
    client = make_client({"1": (500, "")})
    outcome = collect_once(mockshop_list_source(client), [])
    assert outcome.status == "failed"
    assert "HTTP 500" in outcome.error_message
