"""원가 지표 레코드 작업 두 개. 수집 실패가 서로 섞이지 않게 출처마다 따로 둔다.

- cost-worldbank: World Bank 월별 원자재 가격, 최근 24개월 (값을 고쳐 올리는 경우를 따라간다)
- cost-ecos: ECOS 네 통계표의 월별 항목 전부, 최근 3개월 (물가지수는 몇 달 뒤 고쳐 올리기도 한다)

한 번에 처음부터 채우는 것은 `flowdeck costs backfill`로 한다.
"""

from collections.abc import Callable
from datetime import date

from flowdeck.costs import ecos, worldbank
from flowdeck.records.source import Field, RecordSource

WORLDBANK_JOB = "cost-worldbank"
ECOS_JOB = "cost-ecos"
JOBS = (WORLDBANK_JOB, ECOS_JOB)
WORLDBANK_MONTHS = 24
ECOS_MONTHS = 3
FIELDS = (
    Field("source"),
    Field("series"),
    Field("name"),
    Field("period"),
    # 자료가 아직 없는 달은 빈 값으로 온다. 빈 값 비율은 점검하지 않는다
    Field("value", required=False),
    Field("unit", required=False),
)


def months_back(today: date, months: int) -> date:
    index = today.year * 12 + today.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def worldbank_source(today: Callable[[], date] = date.today, transport=None) -> RecordSource:
    return RecordSource(
        job=WORLDBANK_JOB,
        key="id",
        fields=FIELDS,
        fetch=lambda: worldbank.fetch_monthly(months_back(today(), WORLDBANK_MONTHS), transport),
    )


def ecos_source(client: ecos.EcosClient, today: Callable[[], date] = date.today) -> RecordSource:
    return RecordSource(
        job=ECOS_JOB,
        key="id",
        fields=FIELDS,
        fetch=lambda: ecos.fetch_tables(client, months_back(today(), ECOS_MONTHS), today()),
    )
