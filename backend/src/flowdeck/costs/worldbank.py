"""World Bank 원자재 월별 가격 (Pink Sheet, CMO Historical Data Monthly).

라이선스: CC BY 4.0. 출처 표시 "The World Bank: Commodity Price Data (The Pink Sheet)".
월 1회(보통 첫 영업일) 갱신된다. 파일 주소가 갱신마다 바뀌어서 안내 페이지에서 링크를 찾는다.
"""

import io
import re
import zipfile
from datetime import date

import httpx
import openpyxl

from flowdeck.polite_http import USER_AGENT
from flowdeck.records.source import FetchError, Row

PAGE_URL = "https://www.worldbank.org/en/research/commodity-markets"
SOURCE = "worldbank"
SHEET = "Monthly Prices"
_LINK = re.compile(r"https://[^\"']+CMO-Historical-Data-Monthly\.xlsx")
_PERIOD = re.compile(r"^(\d{4})M(\d{2})$")


def find_link(html: str) -> str:
    m = _LINK.search(html)
    if not m:
        raise FetchError(
            "안내 페이지에 월별 가격 파일(CMO-Historical-Data-Monthly.xlsx) 링크가 없음"
        )
    return m[0]


def _number(value: object) -> float | None:
    if isinstance(value, int | float):
        return float(value)
    return None  # "…"(자료 없음) 등


def parse_monthly(content: bytes, since: date) -> list[Row]:
    """엑셀 파일 → (원자재, 월)마다 한 행. since(그달 1일) 이후만."""
    try:
        sheet = openpyxl.load_workbook(io.BytesIO(content), read_only=True)[SHEET]
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as e:
        raise FetchError(f"월별 가격 파일을 읽지 못함: {e!r}") from e
    rows = list(sheet.iter_rows(values_only=True))
    # 이름 줄 바로 아래가 단위 줄이고, 그 아래부터 1960M01 같은 월이다
    header = next(
        (
            i
            for i, r in enumerate(rows)
            if r and r[0] is None and any(isinstance(c, str) for c in r[1:])
        ),
        None,
    )
    if header is None:
        raise FetchError("월별 가격 파일에서 원자재 이름 줄을 찾지 못함")
    names, units = rows[header], rows[header + 1]
    out: list[Row] = []
    for r in rows[header + 2 :]:
        m = _PERIOD.match(str(r[0] or ""))
        if not m:
            continue
        period = date(int(m[1]), int(m[2]), 1)
        if period < since:
            continue
        for col in range(1, len(names)):
            name = names[col]
            if not isinstance(name, str) or not name.strip():
                continue
            name = name.strip()
            unit = units[col].strip("() ") if isinstance(units[col], str) else None
            out.append(
                {
                    "id": f"{SOURCE}:{name}:{period:%Y-%m}",
                    "source": SOURCE,
                    "series": name,
                    "name": name,
                    "unit": unit,
                    "period": f"{period:%Y-%m}",
                    "value": _number(r[col]),
                }
            )
    return out


def fetch_monthly(since: date, transport: httpx.BaseTransport | None = None) -> list[Row]:
    with httpx.Client(
        timeout=60, transport=transport, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    ) as http:
        page = http.get(PAGE_URL)
        if page.status_code != 200:
            raise FetchError(f"World Bank 안내 페이지: HTTP {page.status_code}")
        response = http.get(find_link(page.text))
        if response.status_code != 200:
            raise FetchError(f"World Bank 월별 가격 파일: HTTP {response.status_code}")
        return parse_monthly(response.content, since)
