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
    "동아오츠카": ("동아오츠카",),
    # 참가격 상품은 없지만 같은 기사에 자주 같이 나오는 빵집·외식 회사. 이들 문장의 날짜가
    # 다른 회사 발표로 붙지 않게 회사로 알아본다 (2026-08-14 "파리바게뜨 25일부터…삼립은 내달")
    "파리바게뜨": ("파리바게뜨", "파바"),
    "뚜레쥬르": ("뚜레쥬르", "CJ푸드빌"),
    "던킨": ("던킨", "비알코리아"),
    "배스킨라빈스": ("배스킨라빈스",),
    "파파존스": ("파파존스",),
}

# 참가격 상품을 만드는 회사(빵집·외식 회사는 뺀다). 회사마다 따로 검색한다
MAKERS: tuple[str, ...] = tuple(
    n for n in COMPANIES if n not in ("파리바게뜨", "뚜레쥬르", "던킨", "배스킨라빈스", "파파존스")
)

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

_HIKE = ("인상", "올린다", "올려", "오른다", "올렸다", "%↑")
_NOT_HIKE = ("인하", "내린다", "내려", "동결")
_PRICE = ("가격", "출고가", "소비자가", "판매가")
_EXCLUDE = ("제외", "동결", "그대로", "유지")
# "당분간 소주 가격 안 올린다", "인상하지 않기로" (2026-12-09 하이트진로 기사)
_NEGATION = re.compile(
    r"안\s*올|인상하지\s*않|올리지\s*않|인상\s*(?:계획은\s*)?없|인상을?\s*보류|철회"
)


def clean(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def published(pub_date: str) -> datetime:
    return parsedate_to_datetime(pub_date)


def is_hike(text: str) -> bool:
    if not any(w in text for w in _PRICE):
        return False
    if not any(w in text for w in _HIKE):
        return False
    # 담합 수사 기사는 과거 인상을 다루고 날짜가 수사·재판 일정이다(2026-12-11 첫 실행 오탐 4건)
    if "담합" in text:
        return False
    # "인하"만 있고 "인상"이 없는 기사는 뺀다
    return "인상" in text or not any(w in text for w in _NOT_HIKE)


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


def _approximate(text: str, pub: date) -> list[date]:
    """날을 밝히지 않은 시행 시점. '이달 중'은 발표일, '1월부터'·'다음 달 중'은 그달 1일로 둔다."""
    out = []
    for m in re.finditer(r"(내년\s*)?(?<!\d)(\d{1,2})월\s*(?:중|부터|초|께)", text):
        month = int(m[2])
        if not 1 <= month <= 12:
            continue
        year = pub.year + 1 if m[1] or month < pub.month - 6 else pub.year
        out.append(
            max(date(year, month, 1), pub)
            if year == pub.year and month == pub.month
            else date(year, month, 1)
        )
    if re.search(r"(?:이달|이번\s?달)\s*(?:중|부터|안|내)", text):
        out.append(pub)
    if re.search(r"(?:다음\s?달|내달)\s*(?:중|부터|초)", text):
        out.append(date(*_shift_month(pub.year, pub.month, 1), 1))
    return out


def effective_date(text: str, pub: date) -> tuple[date | None, bool]:
    """시행일과 그 날이 기사에 날짜로 나왔는지.

    '8월 1일부터', '오는 17일부터', '다음 달 1일부터', '이달 16일부터', '지난 17일부터'는 그날
    (여럿이면 가장 이른 날. 마트 30일, 편의점 다음 달 1일). 날을 밝히지 않은 '이달 중',
    '내년 1월부터'는 어림한 날과 False."""
    exact = [d for d in _candidates(text, pub) if d is not None]
    if exact:
        return min(exact), True
    rough = _approximate(text, pub)
    return (min(rough), False) if rough else (None, False)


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


def sentences(text: str) -> list[str]:
    # "5.8%"의 점에서 끊지 않는다: 마침표 뒤에 빈칸이 올 때만 문장 끝으로 본다
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+|(?<=…)\s*|\n", text) if x.strip()]


def _ordered_companies(title: str, description: str) -> list[str]:
    """제목에서 나온 순서, 그다음 요약에서 나온 순서."""
    order: list[str] = []
    for text in (title, description):
        found = []
        for name, aliases in COMPANIES.items():
            positions = [text.find(a) for a in aliases if a in text]
            if positions and name not in order:
                found.append((min(positions), name))
        order += [name for _, name in sorted(found)]
    return order


def extract(item: dict) -> dict:
    """뉴스 검색 결과 한 건 → 레코드. 인상 발표를 못 뽑은 항목은 company 등이 None.

    여러 회사를 다룬 기사가 많아서(파리바게뜨 25일부터 5%…삼립은 내달 9%대) 시행일과 인상률은
    그 회사 이름이 나온 문장에서만 뽑는다. 회사는 제목에서 먼저 나온 회사부터, 그 회사 문장에
    인상 표현이 있고 부정("안 올린다", "인상하지 않기로")이 없는 첫 회사."""
    title, description = clean(item.get("title", "")), clean(item.get("description", ""))
    pub = published(item["pubDate"])
    text = f"{title}. {description}"
    row = {
        "id": item.get("originallink") or item.get("link"),
        "published": pub.isoformat(),
        "title": title,
        "description": description,
        "link": item.get("originallink") or item.get("link"),
        "hike": False,
        "company": None,
        "effective": None,
        "effective_exact": None,
        "avg_rise": None,
    }
    if not is_hike(text):
        return row
    parts = sentences(text)
    names = _ordered_companies(title, description)
    for name in names:
        # 회사가 하나뿐인 기사는 회사 이름이 없는 문장("햇반 오른다…", "이달 중 순차 적용")도
        # 그 회사 이야기다
        local = (
            text
            if len(names) == 1
            else " ".join(x for x in parts if any(a in x for a in COMPANIES[name]))
        )
        if not any(w in local for w in _HIKE) or _NEGATION.search(local):
            continue
        effective, exact = effective_date(local, pub.date())
        row.update(
            hike=True,
            company=name,
            effective=effective.isoformat() if effective else None,
            effective_exact=exact if effective else None,
            avg_rise=average_rise(local),
        )
        break
    return row
