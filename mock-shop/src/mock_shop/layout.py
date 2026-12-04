"""목록 페이지 구조 변경 규칙. 레코드 작업의 데이터 점검(ADR-0015)을 맞춰 볼 정답이다.

create_app(layout_changes=True)일 때만 적용한다. 운영 가격 수집과 백엔드 파서 테스트 HTML은
규칙 없이 만든다. 가격 규칙(pricing.py)처럼 한국 시간 기준 날짜와 시(hour)만으로 정해진다.

실제 사이트 개편은 고칠 때까지 이어지지만, 여기서는 몇 시간 뒤 원래대로 돌아온다. 정답이 있는
구간을 여러 번 만들려는 것이다.
"""

from datetime import datetime

from mock_shop.pricing import KST, _window

# 상품 행 li.product-item → li.product-card. 수집기는 0건을 읽는다
LIST_ITEM_RENAMED = "list_item_renamed"
# 목록 최저가 span.lowest-price → span.from-price. 행은 그대로, 가격만 빈다
PRICE_RENAMED = "price_renamed"
# 다음 페이지 링크 a.next → a.more. 1쪽(5건)만 읽힌다
NEXT_RENAMED = "next_renamed"
# 목록과 상품 페이지가 429를 돌려준다
RATE_LIMITED = "rate_limited"

# 규칙별 (하루에 생길 확률, 이어지는 시간)
RULES: dict[str, tuple[float, int]] = {
    LIST_ITEM_RENAMED: (1 / 20, 6),
    PRICE_RENAMED: (1 / 20, 6),
    NEXT_RENAMED: (1 / 20, 6),
    RATE_LIMITED: (1 / 30, 2),
}


def changes_at(at: datetime) -> tuple[str, ...]:
    local = at.astimezone(KST)
    day = local.date().isoformat()
    return tuple(
        name
        for name, (probability, hours) in RULES.items()
        if _window(("layout", name, day), probability, hours, local.hour)
    )
