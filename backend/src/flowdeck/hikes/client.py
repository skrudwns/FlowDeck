"""네이버 뉴스 검색 API 클라이언트 (https://developers.naver.com/docs/serviceapi/search/news/news.md).

하루 한도는 25,000건이다. 한 번 실행에 검색어 몇 개 × 몇 쪽만 쓴다.
"""

import time

import httpx

from flowdeck.records.source import FetchError

URL = "https://openapi.naver.com/v1/search/news.json"
DISPLAY = 100
MAX_CALLS = 30


class NaverNewsClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        transport: httpx.BaseTransport | None = None,
        delay_seconds: float = 0.2,
        max_calls: int = MAX_CALLS,
    ) -> None:
        self._http = httpx.Client(
            timeout=30,
            transport=transport,
            headers={"X-Naver-Client-Id": client_id, "X-Naver-Client-Secret": client_secret},
        )
        self._delay = delay_seconds
        self.calls = 0
        self.max_calls = max_calls

    def search(self, query: str, start: int = 1) -> list[dict]:
        """최신순 기사 목록 (title, description, link, originallink, pubDate)."""
        if self.calls >= self.max_calls:
            raise FetchError(f"한 번 실행의 요청 상한 {self.max_calls}건에 닿음")
        if self.calls:
            time.sleep(self._delay)
        self.calls += 1
        params = {"query": query, "display": DISPLAY, "start": start, "sort": "date"}
        try:
            response = self._http.get(URL, params=params)
        except httpx.TransportError as e:
            raise FetchError(f"네이버 뉴스 검색 연결 실패: {e!r}") from e
        if response.status_code != 200:
            raise FetchError(f"네이버 뉴스 검색 {response.status_code}: {response.text[:120]}")
        return response.json().get("items", [])

    def close(self) -> None:
        self._http.close()
