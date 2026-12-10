"""브리프 카드 목록: 카드마다 검증 결과(적중률, 구간, 기준선, 등급)를 한곳에 둔다.

브리프 문구와 실제 적중률 채점(ADR-0020)이 이 값을 읽는다. 수치는 AN-0010(Neon 관측 테이블,
2024-11-08 ~ 2026-11-20 조사일 48개)에서 왔다. 다시 재면 여기만 고친다.

등급 (AN-0010 규칙):
- verified(검증됨): 95% 구간 하한이 통과 기준 이상이고 단순 규칙보다 낫다
- weak(근거 약함): 점추정만 기준 이상이거나, 판정한 조사일이 10개 미만
- 기준선보다 낫지 않은 카드는 적중률을 쓰지 않고 관측 사실만 쓴다(observation_only)
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Insight:
    key: str
    name: str
    # 다음 조사일에도 맞은 비율과 95% 구간 (조사일 단위 블록 부트스트랩)
    rate: float
    low: float | None
    high: float | None
    # 정보 없이 찍는 단순 규칙의 적중률과 그 규칙의 설명
    baseline: float
    baseline_rule: str
    grade: str  # verified / weak
    judged: int
    dates: int
    source: str
    observation_only: bool = False

    def evidence(self) -> str:
        """브리프에 붙이는 근거 한 줄."""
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
            key="confirmed", name="확인된 최저가 체인(두 조사 연속)",
            rate=0.847, low=0.831, high=0.861,
            baseline=0.746, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=11942, dates=46, source="AN-0008, AN-0010",
        ),
        Insight(
            key="current", name="이번 조사 최저가 체인",
            rate=0.754, low=0.736, high=0.772,
            baseline=0.674, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=16780, dates=47, source="AN-0008, AN-0010",
        ),
        Insight(
            key="unit_lowest", name="분류별 단위가격 최저 상품",
            rate=0.814, low=0.794, high=0.835,
            baseline=0.744, baseline_rule="'그 분류에서 가장 자주 최저였던 상품'이라고 찍는 규칙",
            grade="verified", judged=2881, dates=47, source="AN-0009, AN-0010",
        ),
        Insight(
            key="lowest_chain", name="상품 전체로 가장 싼 체인",
            rate=0.909, low=0.818, high=0.977,
            baseline=0.932, baseline_rule="'가장 자주 최저였던 체인'이라고 찍는 규칙",
            grade="weak", judged=44, dates=44, source="AN-0009, AN-0010",
            observation_only=True,
        ),
        Insight(
            key="position_shift", name="12주 동안 2%p 넘게 움직인 체인 위치",
            rate=0.746, low=0.611, high=0.867,
            baseline=0.381, baseline_rule="방향을 동전으로 정하는 규칙",
            grade="weak", judged=59, dates=31, source="AN-0009, AN-0010",
        ),
        Insight(
            key="rise_kept", name="이마트·현대백화점 5% 이상 인상 유지",
            rate=0.742, low=None, high=None,
            baseline=0.701, baseline_rule="같은 조사일 다른 체인의 인상 유지율",
            grade="weak", judged=62, dates=1, source="AN-0009, AN-0010",
        ),
    )
}  # fmt: skip
