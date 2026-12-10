"""인상 기사 수집 작업: 검색어마다 최신 기사를 받아 레코드로 (ADR-0015 레코드 작업)."""

from flowdeck.hikes.client import NaverNewsClient
from flowdeck.hikes.extract import COMPANIES, MAKERS, extract
from flowdeck.records.source import Field, RecordSource

JOB = "price-hike-news"
# 인상 발표 기사에 흔히 나오는 표현. 최신순으로 쪽마다 100건
QUERIES = ("출고가 인상", "가격 인상 평균", "권장소비자가격 인상")
PAGES = 2
# 일반 검색어만으로는 기사가 많은 날 묻히고, 요약이 잘려 시행일이 빠진다(2026-12-11 첫 실행에서
# 해태제과·동원F&B를 놓침). 참가격 상품을 만드는 회사마다 한 쪽씩 더 찾는다
COMPANY_QUERY = "{} 가격 인상"


def fetch(client: NaverNewsClient) -> list[dict]:
    seen: dict[str, dict] = {}
    searches = [(q, 1 + page * 100) for q in QUERIES for page in range(PAGES)]
    searches += [(COMPANY_QUERY.format(COMPANIES[name][0]), 1) for name in MAKERS]
    for query, start in searches:
        for item in client.search(query, start=start):
            row = extract(item)
            if row["id"]:
                seen.setdefault(row["id"], row)
    return list(seen.values())


def hike_source(client: NaverNewsClient) -> RecordSource:
    return RecordSource(
        job=JOB,
        key="id",
        fields=(
            Field("id"),
            Field("published"),
            Field("title"),
            Field("link"),
            Field("company", required=False),
            Field("effective", required=False),
            Field("avg_rise", required=False),
        ),
        fetch=lambda: fetch(client),
    )
