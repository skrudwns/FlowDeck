"""연습 쇼핑몰 상품 목록 레코드 작업. 레코드 작업의 첫 예 (ADR-0015).

목록 페이지만 돌며 상품 ID, 이름, 목록에 보이는 최저가를 모은다. 가격 수집(mockshop-prices)과
따로 돈다.
"""

from flowdeck.mockshop.client import MockShopClient
from flowdeck.mockshop.parser import parse_list_rows
from flowdeck.records.source import FetchError, Field, RecordSource, Row

JOB = "mockshop-list"
# 다음 페이지 링크가 잘못돼 끝없이 도는 일을 막는다. 지금 목록은 2쪽
MAX_LIST_PAGES = 50


def fetch_listing(client: MockShopClient) -> list[Row]:
    rows: list[Row] = []
    for page in range(1, MAX_LIST_PAGES + 1):
        response = client.fetch_list(page)
        if response.status_code != 200:
            raise FetchError(f"상품 목록 {page}쪽: HTTP {response.status_code}")
        page_rows, has_next = parse_list_rows(response.text)
        rows.extend(page_rows)
        if not has_next:
            return rows
    raise FetchError(f"상품 목록이 {MAX_LIST_PAGES}쪽을 넘음")


def mockshop_list_source(client: MockShopClient) -> RecordSource:
    return RecordSource(
        job=JOB,
        key="product_id",
        fields=(Field("product_id"), Field("name"), Field("lowest_price")),
        fetch=lambda: fetch_listing(client),
    )
