"""NAVER API HUB 뉴스 검색 클라이언트 (https://api.ncloud-docs.com/docs/naver-api-hub-search-news).

네이버 개발자센터의 검색 API는 2026-07-31에 신규 신청이 끝나고 NCP NAVER API HUB로 옮겨 갔다
(ADR-0002 돌아보기). 주소와 인증 헤더가 개발자센터와 다르다. 키는 NCP 콘솔 > NAVER API HUB >
Application에서 받는다. 하루 한도는 25,000건이다(2026-11-24 문서). 한 번 실행에 40건쯤 쓴다.
"""

import time

import httpx

from flowdeck.records.source import FetchError

URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"
DISPLAY = 100
MAX_CALLS = 60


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
            headers={"X-NCP-APIGW-API-KEY-ID": client_id, "X-NCP-APIGW-API-KEY": client_secret},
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
        params = {
            "query": query,
            "display": DISPLAY,
            "start": start,
            "sort": "date",
            "format": "json",
        }
        try:
            response = self._http.get(URL, params=params)
        except httpx.TransportError as e:
            raise FetchError(f"네이버 뉴스 검색 연결 실패: {e!r}") from e
        if response.status_code == 429:
            raise FetchError("네이버 뉴스 검색 하루 한도(25,000건)를 넘음")
        if response.status_code != 200:
            raise FetchError(f"네이버 뉴스 검색 {response.status_code}: {response.text[:120]}")
        return response.json().get("items", [])

    def close(self) -> None:
        self._http.close()
