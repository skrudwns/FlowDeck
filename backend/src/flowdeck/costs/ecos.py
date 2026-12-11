"""한국은행 ECOS Open API 클라이언트.

이용약관 제5조①: "이용자는 통계정보를 상업적으로 이용할 수 있습니다". 출처는 한국은행.
통계표 코드는 2026-12-11 ECOS 통계 항목 목록으로 확인했다.
"""

import time
from datetime import date

import httpx

from flowdeck.records.source import FetchError, Row

BASE_URL = "https://ecos.bok.or.kr/api"
SOURCE = "ecos"
# 통계표 → 이름. 월(M) 주기 항목을 통계표째 받는다 (항목 코드를 비우면 모든 항목)
TABLES = {
    "731Y004": "주요국 통화의 대원화환율",
    "901Y009": "소비자물가지수",
    "401Y015": "수입물가지수(기본분류)",
    "404Y014": "생산자물가지수(기본분류)",
}
# 둘째 항목 묶음은 하나만 남긴다: 환율은 월평균, 수입물가는 원화기준(환율을 반영한 값).
# 말일자료, 달러기준, 계약통화기준까지 다 받으면 행 수가 두세 배가 된다
KEEP_SECOND = {"731Y004": "0000100", "401Y015": "W"}
PAGE = 10000
MAX_CALLS = 60
# ECOS 응답 시간은 같은 크기 요청도 5~20초로 들쭉날쭉하다(2026-12-11 확인). 이력 채워 넣기에서
# 60초 읽기 시간 초과가 한 번 났다. 시간 초과·연결 실패·5xx는 기다렸다 다시 보낸다
TIMEOUT = 120
# 이력 채워 넣기는 1년씩 나눠 받는다. 10년 범위는 뒤쪽 쪽을 달라고 하면 ECOS가 "검색범위가
# 적정범위를 초과하여 1분 TIMEOUT"(ERROR-400)으로 거절했다(2026-12-11, 수입물가 401Y015).
# 1년 범위는 통계표마다 대개 1만 행 안쪽이라 한두 쪽이다
BACKFILL_YEARS = 1
# 이력 채워 넣기의 요청 상한: 2010년부터 17년 × 통계표 4개 × 1~2쪽
BACKFILL_MAX_CALLS = 300
RETRY_WAITS = (5, 15)


class EcosClient:
    def __init__(
        self,
        key: str,
        transport: httpx.BaseTransport | None = None,
        delay_seconds: float = 0.3,
        max_calls: int = MAX_CALLS,
        retry_waits: tuple[float, ...] = RETRY_WAITS,
    ) -> None:
        self._key = key
        self._http = httpx.Client(timeout=TIMEOUT, transport=transport)
        self._delay = delay_seconds
        self._retry_waits = retry_waits
        self.calls = 0
        self.max_calls = max_calls

    def search(self, table: str, start: str, end: str, first: int, last: int) -> tuple[int, list]:
        """StatisticSearch 한 쪽. (전체 건수, 행 목록)."""
        if self.calls >= self.max_calls:
            raise FetchError(f"한 번 실행의 ECOS 요청 상한 {self.max_calls}건에 닿음")
        if self.calls:
            time.sleep(self._delay)
        self.calls += 1
        url = (
            f"{BASE_URL}/StatisticSearch/{self._key}/json/kr/{first}/{last}/{table}/M/{start}/{end}"
        )
        response = self._get(table, url)
        if response.status_code != 200:
            raise FetchError(f"ECOS {table}: HTTP {response.status_code}")
        body = response.json()
        if "StatisticSearch" not in body:
            result = body.get("RESULT", {})
            # INFO-200: 해당하는 데이터가 없음
            if result.get("CODE") == "INFO-200":
                return 0, []
            raise FetchError(f"ECOS {table}: {result.get('CODE')} {result.get('MESSAGE')}")
        data = body["StatisticSearch"]
        return int(data["list_total_count"]), data.get("row", [])

    def _get(self, table: str, url: str) -> httpx.Response:
        """시간 초과·연결 실패·5xx면 RETRY_WAITS만큼 기다렸다 다시 보낸다. 다시 보낸 것은 요청
        수(calls)에 세지 않는다: 상한은 한 번 실행에서 보내려는 쪽 수를 막는 것이다."""
        for attempt, wait in enumerate((*self._retry_waits, None)):
            try:
                response = self._http.get(url)
            except httpx.TransportError as e:
                if wait is None:
                    raise FetchError(f"ECOS {table}: 연결 실패 {e!r} ({attempt + 1}번 시도)") from e
            else:
                if response.status_code < 500 or wait is None:
                    return response
            time.sleep(wait)
        raise AssertionError("unreachable")

    def table_rows(self, table: str, start: str, end: str) -> list[dict]:
        total, rows = self.search(table, start, end, 1, PAGE)
        while len(rows) < total:
            _, more = self.search(table, start, end, len(rows) + 1, len(rows) + PAGE)
            if not more:
                break
            rows += more
        return rows

    def close(self) -> None:
        self._http.close()


def _value(text: str | None) -> float | None:
    try:
        return float(text) if text not in (None, "") else None
    except ValueError:
        return None


def to_rows(table: str, items: list[dict]) -> list[Row]:
    out: list[Row] = []
    for item in items:
        codes = [item.get(f"ITEM_CODE{i}") for i in range(1, 5)]
        names = [item.get(f"ITEM_NAME{i}") for i in range(1, 5)]
        if table in KEEP_SECOND and codes[1] != KEEP_SECOND[table]:
            continue
        code = "/".join(c for c in codes if c)
        t = item.get("TIME", "")
        if not code or len(t) != 6:
            continue
        period = f"{t[:4]}-{t[4:]}"
        series = f"{table}:{code}"
        out.append(
            {
                "id": f"{SOURCE}:{series}:{period}",
                "source": SOURCE,
                "series": series,
                "name": f"{TABLES.get(table, table)} / " + " / ".join(n for n in names if n),
                "unit": item.get("UNIT_NAME") or None,
                "period": period,
                "value": _value(item.get("DATA_VALUE")),
            }
        )
    return out


def fetch_tables(client: EcosClient, since: date, until: date) -> list[Row]:
    start, end = f"{since:%Y%m}", f"{until:%Y%m}"
    return [row for t in TABLES for row in to_rows(t, client.table_rows(t, start, end))]
