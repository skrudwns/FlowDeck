"""인상 기사 수집 작업: 검색어마다 최신 기사를 받아 레코드로 (ADR-0015 레코드 작업)."""

from flowdeck.hikes.client import NaverNewsClient
from flowdeck.hikes.extract import extract
from flowdeck.records.source import Field, RecordSource

JOB = "price-hike-news"
# 인상 발표 기사에 흔히 나오는 표현. 최신순으로 쪽마다 100건
QUERIES = ("출고가 인상", "가격 인상 평균", "권장소비자가격 인상")
PAGES = 2


def fetch(client: NaverNewsClient) -> list[dict]:
    seen: dict[str, dict] = {}
    for query in QUERIES:
        for page in range(PAGES):
            for item in client.search(query, start=1 + page * 100):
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
