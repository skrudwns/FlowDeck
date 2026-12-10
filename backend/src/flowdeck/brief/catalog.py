"""인사이트 목록: 인사이트마다 무엇에 답하고, 얼마나 믿을 수 있는지를 한곳에 둔다 (ADR-0021).

- 관측(observation): 조사일에 본 값. 적중률 대신 조사일과 체인 수를 근거로 붙인다.
- 예측(prediction): 다음 조사에도 맞는다고 말하는 것. AN-0010의 적중률, 95% 구간, 단순 기준선,
  등급이 있다. 수치는 Neon 관측 테이블(2024-11-08 ~ 2026-11-20 조사일 48개)에서 왔다.

브리프 문구, 답 항목(answers.py), 실제 적중률 채점(ADR-0020)이 이 값을 읽는다. 다시 재면 여기만
고친다. 여기 없는 예측은 내지 않는다.

등급 (AN-0010 규칙):
- verified(검증됨): 95% 구간 하한이 통과 기준 이상이고 단순 규칙보다 낫다
- weak(근거 약함): 점추정만 기준 이상이거나, 판정한 조사일이 10개 미만
- 기준선보다 낫지 않은 카드는 적중률을 쓰지 않고 관측 사실만 쓴다(observation_only)
"""

from dataclasses import dataclass

# 질문 틀 (ADR-0021). 키 → 사람이 읽는 이름
PURPOSES = {
    "sourcing": "매입처",
    "substitute": "대체 상품",
    "watch": "가격 변동 감시",
    "my_price": "내 가격 점검",
}


@dataclass(frozen=True)
class Insight:
    key: str
    name: str
    kind: str  # observation / prediction
    # 이 인사이트를 쓰는 질문 틀 (PURPOSES의 키)
    answers: tuple[str, ...]
    # 계산에 필요한 최소 조건. 못 채우면 답 항목을 만들지 않는다
    requires: str
    source: str
    # 아래는 예측만. 다음 조사일에도 맞은 비율과 95% 구간 (조사일 단위 블록 부트스트랩)
    rate: float | None = None
    low: float | None = None
    high: float | None = None
    # 정보 없이 찍는 단순 규칙의 적중률과 그 규칙의 설명
    baseline: float | None = None
    baseline_rule: str | None = None
    grade: str | None = None  # verified / weak
    judged: int | None = None
    dates: int | None = None
    # 기준선보다 낫지 않은 예측: 적중률을 쓰지 않고 관측 사실로만 쓴다
    observation_only: bool = False

    @property
    def label(self) -> str:
        """답 항목의 종류: 관측 / 검증된 예측 / 근거 약한 예측."""
        if self.kind == "observation" or self.observation_only:
            return "관측"
        return "검증된 예측" if self.grade == "verified" else "근거 약한 예측"

    def evidence(self) -> str:
        """브리프에 붙이는 근거 한 줄."""
        if self.kind == "observation":
            return "조사일의 관측값. 앞으로 어떻게 될지 말하지 않는다"
        if self.observation_only:
            return "관측 사실. 단순 규칙보다 나은 예측이 아니라 적중률은 적지 않는다"
        span = f", 95% 구간 {self.low:.0%}~{self.high:.0%}" if self.low is not None else ""
        text = (
            f"지난 2년 자료로 되짚어 보면 다음 조사에도 {self.rate:.1%}가 맞았다{span}. "
            f"{self.baseline_rule}은 {self.baseline:.1%}"
        )
        if self.grade == "weak":
            text = f"근거 약함(판정 {self.judged}건, 조사일 {self.dates}개). " + text
        return text


CATALOG: dict[str, Insight] = {
    i.key: i
    for i in (
        Insight(
            key="confirmed", name="확인된 최저가 체인(두 조사 연속)", kind="prediction",
            answers=("sourcing",), requires="이번·이전 조사 모두 체인 3곳 이상",
            rate=0.847, low=0.831, high=0.861,
            baseline=0.746, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=11942, dates=46, source="AN-0008, AN-0010",
        ),
        Insight(
            key="current", name="이번 조사 최저가 체인", kind="prediction",
            answers=("sourcing",), requires="이번 조사 체인 3곳 이상",
            rate=0.754, low=0.736, high=0.772,
            baseline=0.674, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=16780, dates=47, source="AN-0008, AN-0010",
        ),
        Insight(
            key="unit_lowest", name="분류별 단위가격 최저 상품", kind="prediction",
            answers=("substitute",), requires="같은 분류·같은 기준량 상품 3개 이상",
            rate=0.814, low=0.794, high=0.835,
            baseline=0.744, baseline_rule="'그 분류에서 가장 자주 최저였던 상품'이라고 찍는 규칙",
            grade="verified", judged=2881, dates=47, source="AN-0009, AN-0010",
        ),
        Insight(
            key="lowest_chain", name="상품 전체로 가장 싼 체인", kind="prediction",
            answers=("sourcing",), requires="체인 3곳 이상 가격이 있는 상품",
            rate=0.909, low=0.818, high=0.977,
            baseline=0.932, baseline_rule="'가장 자주 최저였던 체인'이라고 찍는 규칙",
            grade="weak", judged=44, dates=44, source="AN-0009, AN-0010",
            observation_only=True,
        ),
        Insight(
            key="position_shift", name="12주 동안 2%p 넘게 움직인 체인 위치", kind="prediction",
            answers=("sourcing", "watch"), requires="6번 전 조사일",
            rate=0.746, low=0.611, high=0.867,
            baseline=0.381, baseline_rule="방향을 동전으로 정하는 규칙",
            grade="weak", judged=59, dates=31, source="AN-0009, AN-0010",
        ),
        Insight(
            key="rise_kept", name="이마트·현대백화점 5% 이상 인상 유지", kind="prediction",
            answers=("watch",), requires="이전 조사에 같은 체인 가격",
            rate=0.742, low=None, high=None,
            baseline=0.701, baseline_rule="같은 조사일 다른 체인의 인상 유지율",
            grade="weak", judged=62, dates=1, source="AN-0009, AN-0010",
        ),
        Insight(
            key="chain_prices", name="체인 가격 범위", kind="observation",
            answers=("sourcing", "my_price"), requires="이번 조사 체인 3곳 이상", source="ADR-0017",
        ),
        Insight(
            key="regular_compare", name="그 체인 평소 가격과 비교", kind="observation",
            answers=("sourcing", "watch"), requires="최근 6번 조사 중 세일 아닌 가격 3번 이상",
            source="ADR-0019",
        ),
        Insight(
            key="unit_price", name="단위가격", kind="observation",
            answers=("substitute",), requires="용량 정보", source="ADR-0019",
        ),
        Insight(
            key="chain_position", name="체인 위치(시장 중앙값 대비)", kind="observation",
            answers=("sourcing",), requires="체인 3곳 이상 가격이 있는 상품", source="AN-0009",
        ),
        Insight(
            key="price_change", name="이전 조사보다 오른 가격", kind="observation",
            answers=("watch",), requires="이전 조사에 같은 체인 가격", source="ADR-0021",
        ),
    )
}  # fmt: skip
