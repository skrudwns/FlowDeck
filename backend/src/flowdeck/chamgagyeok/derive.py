"""관측에서 계산하는 값: 단위가격, 평소 가격 (ADR-0019). DB 없이 돈다.

- 단위가격: 참가격이 상품마다 주는 기준량(예: 100g, 100ml, 1개)당 가격. 총 용량과 기준량의 단위가
  다르면(kg와 g 등) 맞춘다. 단위를 모르거나 맞출 수 없으면 None.
- 평소 가격: 최근 조사 몇 번에서 세일 표기가 Y가 아닌 가격 중 가장 자주 나온 값.
  같은 횟수면 더 최근 값. 세일 여부를 판정하지 않는다. 가격만으로 세일을 맞히는 방법은
  재현율 상한이 0.567이었다(AN-0004).
"""

from collections import Counter
from collections.abc import Sequence

UNIT_NAMES = {
    "G": "g", "KG": "kg", "MG": "mg", "ML": "ml", "L": "L", "EA": "개", "ME": "매", "LO": "롤",
    "M0": "m", "MR": "마리", "DA": "단", "PK": "포기", "MA": "망", "BE": "병", "BO": "봉",
    "CA": "캔", "CP": "컵", "PA": "장", "PG": "팩", "PO": "포", "TO": "통", "GO": "구", "JO": "정",
}  # fmt: skip
# 같은 차원으로 맞출 때 쓰는 기준 단위와 배수
_SCALE = {"KG": ("G", 1000.0), "MG": ("G", 0.001), "L": ("ML", 1000.0)}

# 평소 가격을 볼 최근 조사 수와, 그중 세일이 아닌 관측이 최소 몇 번 있어야 하는지
REGULAR_WINDOW = 6
REGULAR_MIN = 3


def _normalize(amount: float, unit: str) -> tuple[float, str]:
    base, scale = _SCALE.get(unit, (unit, 1.0))
    return amount * scale, base


def unit_price(
    price: float,
    total_amount: float | None,
    total_unit: str | None,
    base_amount: float | None,
    base_unit: str | None,
) -> float | None:
    if not (total_amount and total_unit and base_amount and base_unit):
        return None
    total, tu = _normalize(total_amount, total_unit)
    base, bu = _normalize(base_amount, base_unit)
    if tu != bu or total <= 0:
        return None
    return price / total * base


def unit_label(base_amount: float | None, base_unit: str | None) -> str | None:
    if not (base_amount and base_unit):
        return None
    name = UNIT_NAMES.get(base_unit, base_unit)
    amount = f"{base_amount:g}"
    return f"{name}당" if amount == "1" else f"{amount}{name}당"


def regular_price(history: Sequence[tuple[float, bool | None]]) -> float | None:
    """history: 오래된 것부터 (가격, 세일 여부). 마지막 REGULAR_WINDOW개만 본다."""
    recent = [p for p, sale in history[-REGULAR_WINDOW:] if sale is not True]
    if len(recent) < REGULAR_MIN:
        return None
    counts = Counter(recent)
    top = max(counts.values())
    return next(p for p in reversed(recent) if counts[p] == top)
