"""참가격 Open API 클라이언트. 응답은 XML이다."""

import time
import xml.etree.ElementTree as ET

import httpx

from flowdeck.records.source import FetchError

BASE_URL = "https://apis.data.go.kr/B551919/ProductPriceInfoService"
# 한 번 실행에서 보내는 요청 상한. 하루 한도 2,000건보다 훨씬 작게 둔다.
# 이력을 처음 채워 넣을 때(backfill)만 더 크게 준다
MAX_CALLS = 200


def parse_rows(text: str) -> list[dict[str, str]]:
    """result 아래 항목들을 dict 목록으로. 오류 응답이면 FetchError."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise FetchError(f"XML이 아닌 응답: {text[:80]!r}") from e
    code = root.findtext("resultCode")
    if code not in ("00", None):
        raise FetchError(f"API 오류 {code}: {root.findtext('resultMsg')}")
    result = root.find("result")
    if result is None:
        return []
    return [{c.tag: (c.text or "").strip() for c in item} for item in result]


class ChamgagyeokClient:
    def __init__(
        self,
        service_key: str,
        delay_seconds: float = 0.2,
        transport: httpx.BaseTransport | None = None,
        max_calls: int = MAX_CALLS,
    ) -> None:
        self._key = service_key
        self._delay = delay_seconds
        self._http = httpx.Client(timeout=60, transport=transport)
        self.calls = 0
        self.max_calls = max_calls

    def rows(self, endpoint: str, **params: str) -> list[dict[str, str]]:
        if self.calls >= self.max_calls:
            raise FetchError(f"한 번 실행의 요청 상한 {self.max_calls}건에 닿음")
        if self.calls:
            time.sleep(self._delay)
        self.calls += 1
        # 상세기능마다 인증키 파라미터 이름이 다르다 (serviceKey / ServiceKey). 둘 다 보낸다
        params = {"serviceKey": self._key, "ServiceKey": self._key, **params}
        response = self._http.get(f"{BASE_URL}/{endpoint}", params=params)
        if response.status_code != 200:
            raise FetchError(f"{endpoint}: HTTP {response.status_code}")
        return parse_rows(response.text)

    def close(self) -> None:
        self._http.close()
