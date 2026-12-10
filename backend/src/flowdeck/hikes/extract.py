"""기사 한 건에서 인상 발표를 규칙으로 뽑는다. 못 뽑으면 None으로 두고, 발표로 묶지 않는다."""

import html
import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime

# 회사 → 기사에서 찾을 이름들. 앞에 있는 이름이 먼저 잡힌다(롯데칠성음료가 롯데보다 먼저)
COMPANIES: dict[str, tuple[str, ...]] = {
    "롯데칠성음료": ("롯데칠성",),
    "롯데웰푸드": ("롯데웰푸드", "롯데제과"),
    "CJ제일제당": ("CJ제일제당",),
    "동원F&B": ("동원F&B", "동원에프앤비"),
    "농심": ("농심",),
    "오뚜기": ("오뚜기",),
    "오리온": ("오리온",),
    "동서식품": ("동서식품",),
    "서울우유": ("서울우유",),
    "매일유업": ("매일유업",),
    "남양유업": ("남양유업",),
    "빙그레": ("빙그레",),
    "해태제과": ("해태제과", "해태"),
    "크라운제과": ("크라운제과",),
    "팔도": ("팔도",),
    "삼양식품": ("삼양식품",),
    # "대상"은 "인상 대상은"처럼 흔한 낱말이라 회사 표기만 찾는다
    "대상": ("대상㈜", "대상(주)", "청정원"),
    "사조": ("사조",),
    "풀무원": ("풀무원",),
    "삼립": ("삼립",),
    "하이트진로": ("하이트진로",),
    "오비맥주": ("오비맥주",),
    "코카콜라음료": ("코카콜라음료", "코카콜라"),
    "웅진식품": ("웅진식품",),
    "hy": ("hy는", "hy가", "hy도", "한국야쿠르트"),
    "샘표": ("샘표",),
    "유한킴벌리": ("유한킴벌리",),
    "깨끗한나라": ("깨끗한나라",),
    "LG생활건강": ("LG생활건강",),
    "애경산업": ("애경산업", "애경"),
}

# 회사 → 참가격 상품 이름에서 그 회사 상품을 알아보는 앞부분
BRANDS: dict[str, tuple[str, ...]] = {
    "CJ제일제당": ("CJ", "햇반", "비비고"),
    "동서식품": ("맥심", "카누", "동서"),
    "대상": ("청정원",),
    "롯데웰푸드": ("롯데",),
    "롯데칠성음료": ("칠성", "펩시", "롯데 핫식스"),
    "하이트진로": ("테라", "하이트", "켈리", "참이슬"),
    "오비맥주": ("카스", "한맥"),
    "동원F&B": ("동원",),
    "해태제과": ("해태",),
    "코카콜라음료": ("코카콜라",),
}

_HIKE = ("인상", "올린다", "올려", "오른다", "올렸다")
_NOT_HIKE = ("인하", "내린다", "내려", "동결")
_PRICE = ("가격", "출고가", "소비자가", "판매가")
_EXCLUDE = ("제외", "동결", "그대로", "유지")


def clean(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def published(pub_date: str) -> datetime:
    return parsedate_to_datetime(pub_date)


def is_hike(text: str) -> bool:
    if not any(w in text for w in _PRICE):
        return False
    if not any(w in text for w in _HIKE):
        return False
    # "인하"만 있고 "인상"이 없는 기사는 뺀다
    return "인상" in text or not any(w in text for w in _NOT_HIKE)


def company(title: str, description: str) -> str | None:
    """제목에서 먼저 나온 회사, 없으면 본문 요약에서 먼저 나온 회사."""
    for text in (title, description):
        found = []
        for name, aliases in COMPANIES.items():
            positions = [text.find(a) for a in aliases if a in text]
            if positions:
                found.append((min(positions), name))
        if found:
            return min(found)[1]
    return None


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    month += delta
    year += (month - 1) // 12
    return year, (month - 1) % 12 + 1


def _safe(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _candidates(text: str, pub: date) -> list[date | None]:
    out: list[date | None] = []
    for m in re.finditer(r"(\d{1,2})월\s*(\d{1,2})일(?:부터|부|자로)", text):
        month, day = int(m[1]), int(m[2])
        year = pub.year + (1 if month < pub.month - 6 else 0) - (1 if month > pub.month + 6 else 0)
        out.append(_safe(year, month, day))
    for m in re.finditer(r"(?:다음\s?달|내달|다음\s?월)\s*(\d{1,2})일", text):
        out.append(_safe(*_shift_month(pub.year, pub.month, 1), int(m[1])))
    for m in re.finditer(r"(?:이달|이번\s?달)\s*(\d{1,2})일", text):
        out.append(_safe(pub.year, pub.month, int(m[1])))
    # 월 없이 'N일부터'. 앞에 'M월'·'다음 달'·'이달'이 붙은 것은 위에서 셌다
    for m in re.finditer(
        r"(?<![월달\d])(?<!월\s)(?<!달\s)(오는|지난)?\s*(?<!\d)(\d{1,2})일(?:부터|부)", text
    ):
        day = int(m[2])
        if m[1] == "지난" or (m[1] is None and day <= pub.day):
            y, mo = (
                (pub.year, pub.month) if day <= pub.day else _shift_month(pub.year, pub.month, -1)
            )
        else:
            y, mo = (
                (pub.year, pub.month) if day >= pub.day else _shift_month(pub.year, pub.month, 1)
            )
        out.append(_safe(y, mo, day))
    return out


def effective_date(text: str, pub: date) -> date | None:
    """시행일. '8월 1일부터', '오는 17일부터', '다음 달 1일부터', '이달 16일부터',
    '지난 17일부터'. 여러 날짜가 나오면(마트 30일, 편의점 다음 달 1일) 가장 이른 날.
    날짜 없이 '이달부터'처럼만 쓴 기사는 None."""
    found = [d for d in _candidates(text, pub) if d is not None]
    return min(found) if found else None


def average_rise(text: str) -> float | None:
    m = re.search(r"평균\s*(\d{1,2}(?:\.\d)?)\s*%", text)
    return float(m[1]) / 100 if m else None


def _token(name: str, brands: tuple[str, ...]) -> str:
    """참가격 상품 이름에서 기사와 맞춰 볼 부분: 용량 괄호와 회사·브랜드 앞부분을 뺀다."""
    base = re.sub(r"\(.*?\)", "", name).strip()
    for b in sorted(brands, key=len, reverse=True):
        if base.startswith(b) and base[len(b) :].strip():
            return base[len(b) :].strip()
    return base


def brands_for(name: str) -> tuple[str, ...]:
    return BRANDS.get(name, (name,))


def match_goods(text: str, company_name: str, products: dict[str, str]) -> list[str]:
    """기사에 이름이 나오고, 같은 문장에 '제외·동결·그대로'가 없는 그 회사 참가격 상품."""
    brands = brands_for(company_name)
    sentences = re.split(r"[.!?]\s|\n", text)
    out = []
    for good, name in products.items():
        if not any(name.startswith(b) for b in brands):
            continue
        token = _token(name, brands)
        if len(token) < 2:
            continue
        hits = [s for s in sentences if token in s]
        if hits and not all(any(w in s for w in _EXCLUDE) for s in hits):
            out.append(good)
    return sorted(out, key=int)


def extract(item: dict) -> dict:
    """뉴스 검색 결과 한 건 → 레코드. 인상 기사가 아니거나 못 뽑은 항목은 None."""
    title, description = clean(item.get("title", "")), clean(item.get("description", ""))
    pub = published(item["pubDate"])
    text = f"{title}. {description}"
    hike = is_hike(text)
    effective = effective_date(text, pub.date()) if hike else None
    return {
        "id": item.get("originallink") or item.get("link"),
        "published": pub.isoformat(),
        "title": title,
        "description": description,
        "link": item.get("originallink") or item.get("link"),
        "hike": hike,
        "company": company(title, description) if hike else None,
        "effective": effective.isoformat() if effective else None,
        "avg_rise": average_rise(text) if hike else None,
    }
