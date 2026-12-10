"""참가격 체인 가격 레코드 작업 (chamgagyeok-prices).

가장 최근 조사일 두 개의 가격을 대형마트·슈퍼·백화점 6개 체인 12개 점포에서 받는다.
가격 브리프(flowdeck.brief)가 마지막 통과 실행만 읽는다. 점포와 체인은 AN-0004, AN-0008과 같다.
"""

from collections.abc import Callable
from datetime import date, timedelta

from flowdeck.chamgagyeok.client import ChamgagyeokClient
from flowdeck.records.source import FetchError, Field, RecordSource, Row

JOB = "chamgagyeok-prices"
# 점포 ID → 체인. 같은 체인 안에서는 가격이 거의 같다 (AN-0003). 편의점은 가격대가 달라 뺀다
STORES = {
    "1787": "GS더프레시", "1677": "GS더프레시", "103": "농협", "33": "농협",
    "1520": "롯데슈퍼", "2129": "롯데슈퍼", "682": "신세계백화점", "151": "신세계백화점",
    "707": "이마트", "156": "이마트", "1948": "현대백화점", "55": "현대백화점",
}  # fmt: skip
CHAINS = ("롯데슈퍼", "GS더프레시", "이마트", "현대백화점", "신세계백화점", "농협")
# 조사일을 찾을 때 쓰는 상품(꽃소금). 거의 모든 점포·조사일에 있다 (AN-0004)
PROBE_GOOD = "35"
# 조사일은 대체로 2주 간격 금요일이고 공휴일 주는 빈다. 12주 안에서 최근 두 개를 찾는다
LOOKBACK_WEEKS = 12
SURVEY_DATES = 2


def recent_survey_dates(
    client: ChamgagyeokClient, today: date, count: int = SURVEY_DATES
) -> list[str]:
    """최근 조사일(YYYYMMDD) count개, 오래된 것부터."""
    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    found: list[str] = []
    for week in range(LOOKBACK_WEEKS):
        key = (friday - timedelta(weeks=week)).strftime("%Y%m%d")
        if client.rows("getProductPriceInfoSvc", goodInspectDay=key, goodId=PROBE_GOOD):
            found.append(key)
            if len(found) == count:
                return sorted(found)
    raise FetchError(f"최근 {LOOKBACK_WEEKS}주 안에 조사일이 {count}개 없음 (찾은 것: {found})")


def _price(text: str) -> int | None:
    try:
        return int(float(text))
    except ValueError:
        return None


def product_info(client: ChamgagyeokClient) -> dict[str, dict[str, str]]:
    """goodId → 상품 정보. 분류 이름(category)을 붙인다."""
    products = {p["goodId"]: p for p in client.rows("getProductInfoSvc.do")}
    classes = {
        c["code"]: c["codeName"] for c in client.rows("getStandardInfoSvc.do", classCode="AL")
    }
    for p in products.values():
        p["category"] = classes.get(p.get("goodSmlclsCode", ""), "")
    return products


def _amount(text: str | None) -> float | None:
    try:
        return float(text) if text else None
    except ValueError:
        return None


def price_rows(
    client: ChamgagyeokClient, day: str, products: dict[str, dict[str, str]]
) -> list[Row]:
    """조사일 하나(YYYYMMDD)의 12개 점포 가격."""
    rows: list[Row] = []
    for store, chain in STORES.items():
        for item in client.rows("getProductPriceInfoSvc", goodInspectDay=day, entpId=store):
            good = item.get("goodId", "")
            product = products.get(good, {})
            rows.append(
                {
                    "id": f"{day}:{store}:{good}",
                    "date": f"{day[:4]}-{day[4:6]}-{day[6:]}",
                    "store_id": store,
                    "chain": chain,
                    "good_id": good or None,
                    "name": product.get("goodName") or None,
                    "category": product.get("category") or None,
                    "price": _price(item.get("goodPrice", "")),
                    # Y/N, 빈칸은 모름
                    "sale": item.get("goodDcYn") or None,
                    # 단위가격용 용량 (ADR-0018)
                    "total_amount": _amount(product.get("goodTotalCnt")),
                    "total_unit": product.get("goodTotalDivCode") or None,
                    "base_amount": _amount(product.get("goodBaseCnt")),
                    "base_unit": product.get("goodUnitDivCode") or None,
                }
            )
    return rows


def fetch_prices(client: ChamgagyeokClient, today: date) -> list[Row]:
    dates = recent_survey_dates(client, today)
    products = product_info(client)
    return [row for day in dates for row in price_rows(client, day, products)]


def chamgagyeok_source(
    client: ChamgagyeokClient, today: Callable[[], date] = date.today
) -> RecordSource:
    return RecordSource(
        job=JOB,
        key="id",
        fields=(
            Field("date"),
            Field("chain"),
            Field("good_id"),
            Field("name"),
            Field("price"),
            Field("category", required=False),
            Field("sale", required=False),
            Field("total_amount", required=False),
            Field("total_unit", required=False),
        ),
        fetch=lambda: fetch_prices(client, today()),
    )
