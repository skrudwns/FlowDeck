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

import math
from dataclasses import dataclass

# 근거 카드에 적는 자료 출처와 이용 조건 표시 (ADR-0024, ADR-0025 6절)
DATA_SOURCES = {
    "chamgagyeok": "한국소비자원 참가격 생필품 가격 정보 (공공누리 제1유형: 출처 표시)",
    "ecos": "한국은행 경제통계시스템(ECOS) 수입물가지수(원화기준)·소비자물가지수(국가데이터처 작성)"
    " (ECOS 이용약관 제5조: 출처를 밝히고 상업적 이용 가능)",
}

# AN-0010이 잰 자료 (Neon 관측 테이블)
AN0010_PERIOD = "2024-11-08 ~ 2026-11-20 조사일 48개"
STORES = "체인마다 점포 1~2곳(12곳)만 본다. 점포마다 가격이 다른 롯데슈퍼·농협은 대표성이 약하다"
# 점포마다 가격이 다른 체인 (AN-0003). 이 체인을 이름 붙인 답은 "조사한 점포 기준"이라고 적는다
VARIED_CHAINS = ("롯데슈퍼", "농협")
GAP = "조사가 대체로 2주 간격이라 그 사이의 짧은 할인은 보이지 않는다"
# AN-0015 블라인드 시험의 자료: 규칙을 정할 때 가격을 보지 않은 기간
BLIND_PERIOD = "2021-01 ~ 2024-10 자료(조사일 121개, 점포 12곳 중 10곳이 다름)"

# 질문 틀 (ADR-0021). 키 → 사람이 읽는 이름. 키는 API가 쓰므로 이름이 바뀌어도 그대로 둔다
PURPOSES = {
    "sourcing": "대형 체인 소매가 비교",
    "substitute": "대체 상품",
    "watch": "가격 변동 감시",
    "my_price": "내 가격 점검",
}

# 질문 틀이 답하지 않는 것까지 적은 범위 (AN-0014 1번, 2026-12-11 사용자 결정)
PURPOSE_SCOPES = {
    "sourcing": "대형 체인 6곳(점포 12곳)의 진열 소매가끼리 비교한다."
    " 도매, 식자재 마트, 온라인 B2B의 매입가는 답하지 않는다",
}


def tenths(x: float) -> int:
    return math.floor(x * 10 + 0.5)


def per_ten(low: float, high: float | None = None) -> str:
    """자연 빈도: 0.831~0.861 → "10번 중 8~9번"."""
    lo = tenths(low)
    hi = tenths(high) if high is not None else lo
    return f"10번 중 {lo}번" if lo == hi else f"10번 중 {lo}~{hi}번"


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
    # 공동 1위를 맞음으로 치는 카드: 맞은 것 중 공동 1위 비중과,
    # 공동 1위를 틀림으로 칠 때의 적중률·기준선 (AN-0014)
    tie_share: float | None = None
    strict_rate: float | None = None
    strict_baseline: float | None = None
    # 규칙을 정할 때 보지 않은 기간의 적중률과 95% 구간 (AN-0015). 말하는 적중률이 그 구간 밖이면
    # blind_outside를 켜고 구간도 적는다 (AN-0015 규칙 절의 "제품에 반영")
    blind_rate: float | None = None
    blind_low: float | None = None
    blind_high: float | None = None
    blind_outside: bool = False
    # 아래는 근거 카드 (ADR-0025 1절)
    question: str = ""  # 무엇에 답하나, 한 문장
    rule: str = ""  # 어떻게 쟀나: 판정 규칙 또는 계산
    period: str = ""  # 잰 자료의 기간
    limits: tuple[str, ...] = ()  # 언제 틀리나: 분석 노트 한계에서 사람이 골라 옮긴다
    signal: str | None = None  # 사전 등록 대장의 신호 (예: "AN-0010:C1b")
    data: tuple[str, ...] = ("chamgagyeok",)  # DATA_SOURCES의 키
    # 판정을 묶은 단위(dates가 세는 것). 참가격 카드는 조사일, 원가 카드는 연도
    unit: str = "조사일"
    # "다음 조사에도"로 말하지 않는 예측의 근거 한 줄 (원가 압력: 12개월 안)
    claim: str | None = None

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
        if self.claim is not None:
            return self.claim
        span = (
            f", 95% 구간 {self.low:.0%}~{self.high:.0%}({per_ten(self.low, self.high)})"
            if self.low is not None
            else ""
        )
        text = (
            f"지난 2년 자료로 되짚어 보면 다음 조사에도 {self.rate:.1%}가 맞았다{span}. "
            f"{self.baseline_rule}은 {self.baseline:.1%}"
        )
        if self.tie_share is not None:
            text += ". " + self.tie_text()
        if self.blind_rate is not None:
            text += ". " + self.blind_text()
        if self.grade == "weak":
            text = f"근거 약함(판정 {self.judged}건, {self.unit} {self.dates}개). " + text
        return text

    def tie_text(self) -> str:
        """공동 1위를 맞음으로 친다는 조건과 그 비중."""
        return (
            f"가장 싸거나 같은 값이면 맞음으로 쳤다. 맞은 것의 {self.tie_share:.0%}는 공동 1위였고,"
            f" 빼면 {self.strict_rate:.1%}(단순 규칙 {self.strict_baseline:.1%})"
        )

    def blind_text(self) -> str:
        """처음 보는 기간의 적중률. 말하는 적중률이 그 구간 밖이면 구간과 방향도."""
        text = f"규칙을 정할 때 보지 않은 {BLIND_PERIOD}에서는 {self.blind_rate:.1%}"
        if not self.blind_outside:
            return text + "가 맞았다"
        side = "높았다" if self.blind_rate > self.rate else "낮았다"
        return (
            text + f"(95% 구간 {self.blind_low:.1%}~{self.blind_high:.1%})로 앞의 적중률보다 {side}"
        )


# 카드 목록 판. 적중률·규칙을 바꾸면 올린다. 내보낸 카드마다 남긴다 (ADR-0025 5절)
CATALOG_VERSION = "2026-12-11"

CATALOG: dict[str, Insight] = {
    i.key: i
    for i in (
        Insight(
            key="confirmed", name="확인된 최저가 체인(두 조사 연속)", kind="prediction",
            answers=("sourcing",), requires="이번·이전 조사 모두 체인 3곳 이상",
            rate=0.847, low=0.831, high=0.861,
            baseline=0.746, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=11942, dates=46, source="AN-0008, AN-0010, AN-0014, AN-0015",
            tie_share=0.295, strict_rate=0.597, strict_baseline=0.504,
            blind_rate=0.851, blind_low=0.839, blind_high=0.864,
            question="두 조사 연속 가장 쌌던 체인이 다음 조사에도 가장 쌀까",
            rule="다음 조사일에 체인 3곳 이상 가격이 있을 때, 이름 붙인 체인이"
            " 다음 조사에도 가장 싸면 맞음(공동 1위 인정)",
            period=AN0010_PERIOD, signal="AN-0010:C1b",
            limits=(STORES, GAP, "체인 전체의 가격 정책이 바뀌면 같은 조사일 카드가 함께 틀린다"),
        ),
        Insight(
            key="current", name="이번 조사 최저가 체인", kind="prediction",
            answers=("sourcing",), requires="이번 조사 체인 3곳 이상",
            rate=0.754, low=0.736, high=0.772,
            baseline=0.674, baseline_rule="'그 상품에서 가장 자주 최저가였던 체인'이라고 찍는 규칙",
            grade="verified", judged=16780, dates=47, source="AN-0008, AN-0010, AN-0014, AN-0015",
            tie_share=0.266, strict_rate=0.553, strict_baseline=0.476,
            blind_rate=0.797, blind_low=0.780, blind_high=0.812, blind_outside=True,
            question="이번 조사에서 가장 싼 체인이 다음 조사에도 가장 쌀까",
            rule="다음 조사일에 체인 3곳 이상 가격이 있을 때, 이름 붙인 체인이"
            " 다음 조사에도 가장 싸면 맞음(공동 1위 인정)",
            period=AN0010_PERIOD, signal="AN-0010:C1",
            limits=(STORES, GAP, "이번 조사의 최저가가 행사 가격이면 다음 조사에 바뀌기 쉽다"),
        ),
        Insight(
            key="unit_lowest", name="분류별 단위가격 최저 상품", kind="prediction",
            answers=("substitute",), requires="같은 분류·같은 기준량 상품 3개 이상",
            rate=0.814, low=0.794, high=0.835,
            baseline=0.744, baseline_rule="'그 분류에서 가장 자주 최저였던 상품'이라고 찍는 규칙",
            grade="verified", judged=2881, dates=47, source="AN-0009, AN-0010, AN-0014, AN-0015",
            tie_share=0.080, strict_rate=0.749, strict_baseline=0.679,
            # 반올림 전 구간 하한 81.43%로 말하는 81.4%가 0.03%p 밖 (AN-0015 보정 표)
            blind_rate=0.831, blind_low=0.814, blind_high=0.849, blind_outside=True,
            question="같은 분류에서 단위가격이 가장 싼 상품이 다음 조사에도 가장 쌀까",
            rule="같은 분류·같은 기준량 상품 3개 이상일 때, 다음 조사에도 단위가격 최저면 맞음"
            "(공동 1위 인정)",
            period=AN0010_PERIOD, signal="AN-0010:E1",
            limits=(
                "품질과 브랜드가 다른 상품을 단위가격 하나로 줄 세운다."
                " 대체할 수 있다는 판단이 아니다",
                "용량 정보가 없는 옛 상품은 빠진다", GAP,
            ),
        ),
        Insight(
            key="lowest_chain", name="상품 전체로 가장 싼 체인", kind="prediction",
            answers=("sourcing",), requires="체인 3곳 이상 가격이 있는 상품",
            rate=0.909, low=0.818, high=0.977,
            baseline=0.932, baseline_rule="'가장 자주 최저였던 체인'이라고 찍는 규칙",
            grade="weak", judged=44, dates=44, source="AN-0009, AN-0010",
            observation_only=True,
            question="상품 전체로 보면 어느 체인이 가장 쌀까",
            rule="체인 위치 지수(시장 중앙값 대비)가 다음 조사에도 가장 낮으면 맞음",
            period=AN0010_PERIOD, signal="AN-0010:D1",
            limits=(
                "2년 동안 거의 늘 농협이 가장 쌌다. '가장 자주 최저였던 체인' 규칙보다 낫지 않다",
                "조사일마다 비교하는 상품 묶음이 조금씩 다르다", STORES,
            ),
        ),
        Insight(
            key="position_shift", name="12주 동안 2%p 넘게 움직인 체인 위치", kind="prediction",
            answers=("sourcing", "watch"), requires="6번 전 조사일",
            rate=0.746, low=0.611, high=0.867,
            baseline=0.381, baseline_rule="방향을 동전으로 정하는 규칙",
            grade="weak", judged=59, dates=31, source="AN-0009, AN-0010",
            question="12주 동안 시장 대비 위치가 크게 움직인 체인은 그 방향이 이어질까",
            rule="위치 지수가 6번 전 조사보다 2%p 이상 바뀐 체인이, 다음 조사에도 같은 방향으로"
            " 1%p 이상 바뀌어 있으면 맞음",
            period=AN0010_PERIOD, signal="AN-0010:D3",
            limits=(
                "조사일 31개에서 59번뿐이라 구간이 넓다",
                "조사일마다 비교하는 상품 묶음이 조금씩 다르다", STORES,
            ),
        ),
        Insight(
            key="rise_kept", name="이마트·현대백화점 5% 이상 인상 유지", kind="prediction",
            answers=("watch",), requires="이전 조사에 같은 체인 가격",
            rate=0.742, low=None, high=None,
            baseline=0.701, baseline_rule="같은 조사일 다른 체인의 인상 유지율",
            grade="weak", judged=62, dates=1, source="AN-0009, AN-0010",
            question="이마트·현대백화점이 5% 이상 올린 가격은 다음 조사에도 유지될까",
            rule="직전 조사보다 5% 이상 올린 가격이 다음 조사에도"
            " 올리기 전 가격의 102.5% 이상이면 맞음",
            period="2026-11-06 → 2026-11-20 조사일 한 쌍", signal="AN-0010:C4'",
            limits=(
                "조사일 한 쌍의 결과다. 같은 조사일 카드끼리는 독립이 아니라"
                " 62건보다 근거가 약하다",
                "AN-0008에서 결과를 보고 고른 두 체인이다", STORES,
            ),
        ),
        Insight(
            key="cost_pressure", name="원가 압력(수입물가 급등 뒤 품목 물가)", kind="prediction",
            answers=("watch",), requires="구독 상품 분류가 짝지은 소비자물가 품목에 들고,"
            " 수입물가 품목이 12개월 안에 6개월 15% 넘게 오름",
            rate=0.860, low=0.769, high=0.921,
            baseline=0.322, baseline_rule="급등이 없던 달에 같은 방식으로 잰 비율",
            grade="verified", judged=43, dates=6, unit="연도", source="AN-0013",
            question="원료의 수입물가가 크게 오른 뒤 그 원료로 만드는 품목의 소비자물가가"
            " 12개월 안에 전체 물가보다 더 오를까",
            rule="수입물가지수(원화기준) 맥류및잡곡·콩류·원당의 6개월 변화가 15% 이상이고 앞"
            " 12개월에 같은 신호가 없으면 사건 시작. 짝지은 소비자물가 품목의 지수를 총지수로"
            " 나눈 값이 그 뒤 12개월 중 한 달이라도 3% 넘게 오르면 맞음",
            period="2010-07 ~ 2025-11 사건 시작 11개(연도 6개), 판정 43건",
            signal="AN-0013:S5", data=("ecos",),
            claim="2010년부터 되짚어 보면 이런 급등 뒤 12개월 안에 짝지은 품목의 물가가 전체"
            " 물가보다 3% 넘게 더 오른 비율이 86.0%, 95% 구간 77%~92%(10번 중 8~9번)."
            " 급등이 없던 달은 32.2%. 품목군 평균이라 상품 하나의 가격을 말하지 않는다",
            limits=(
                "소비자물가 품목(품목군) 평균이다. 참가격의 특정 상품이 오른다는 뜻이 아니다",
                "몇 달 뒤인지는 넓게 퍼진다(맞은 경우 3~10개월). 12개월 안이라고만 말한다",
                "급등이 2010~2012년, 2020~2022년에 몰렸다. 연도 6개로 조건(5개)을 겨우 넘었다",
                "정부 물가 관리, 국내 원료, 인건비처럼 이 신호에 없는 요인이 크다",
                "수입물가 품목은 원료 여럿의 평균이다. 맥류및잡곡은 밀과 옥수수를 함께 본다",
            ),
        ),
        Insight(
            key="cost_change", name="원료 수입물가 6개월 변화", kind="observation",
            answers=("watch",), requires="구독 상품 분류가 짝지은 소비자물가 품목에 듦",
            source="AN-0013", data=("ecos",),
            question="구독 상품의 원료 수입물가는 6개월 새 얼마나 바뀌었나",
            rule="수입물가지수(원화기준) 맥류및잡곡·콩류·원당의 마지막 달 값 ÷ 6개월 전 값 - 1",
            period="수입물가지수의 마지막 자료 달",
            limits=(
                "수입물가는 다음 달 중순에 나온다. 브리프 조사일보다 한두 달 늦다",
                "15%보다 작은 변화로는 품목 물가가 더 오를지 말하지 않는다(AN-0013에서 재지 않음)",
            ),
        ),
        Insight(
            key="chain_prices", name="체인 가격 범위", kind="observation",
            answers=("sourcing", "my_price"), requires="이번 조사 체인 3곳 이상", source="ADR-0017",
            question="이 상품은 체인마다 얼마인가",
            rule="이번 조사일 체인별 점포 가격의 중앙값과 최저~최고 범위",
            period="브리프의 조사일",
            limits=(STORES, "2주 사이에 체인 가격 중앙값이 ±5% 밖으로 나가는 일이 27%다(AN-0008)"),
        ),
        Insight(
            key="basket", name="한 곳에서 다 살 때", kind="observation",
            answers=("sourcing",), requires="체인 가격이 있는 구독 상품 3개 이상",
            source="ADR-0021",
            question="구독한 상품을 한 체인에서 다 사면 상품마다 가장 싼 곳에서 산 것보다"
            " 얼마나 더 드나",
            rule="체인마다 그 체인에 가격이 있는 구독 상품만 더한 합계를, 같은 상품을 상품마다"
            " 가장 싼 체인 가격으로 더한 합계와 비교한다. 가격은 체인별 점포 가격의 중앙값",
            period="브리프의 조사일",
            limits=(
                STORES,
                "체인마다 가격이 있는 상품 수가 다르다. 구독 상품의 70% 이상에 가격이 있는 체인만"
                " '한 곳에서 산다면'에 고른다",
                "진열 소매가다. 묶음 할인, 카드 할인, 배송비는 넣지 않는다",
            ),
        ),
        Insight(
            key="regular_compare", name="그 체인 평소 가격과 비교", kind="observation",
            answers=("sourcing", "watch"), requires="최근 6번 조사 중 세일 아닌 가격 3번 이상",
            source="ADR-0019",
            question="지금 가장 싼 가격이 그 체인의 평소 가격보다 싼가 비싼가",
            rule="최근 6번 조사(대개 12주) 중 세일 표기가 아닌 가격에서 가장 자주 나온 값"
            "(같으면 최근 값, 3번 이상 있어야)을 평소 가격으로 보고 비교",
            period="브리프 조사일과 그 앞 6번 조사",
            limits=(
                "12주보다 긴 가격 변화(인상)가 있으면 몇 주 동안 이전 가격과 섞인다",
                "평소보다 싼 가격이 곧 돌아온다는 뜻은 아니다."
                " 2주 뒤에도 절반 넘게 싸다(AN-0009 F1)",
            ),
        ),
        Insight(
            key="unit_price", name="단위가격", kind="observation",
            answers=("substitute",), requires="용량 정보", source="ADR-0019",
            question="같은 양으로 치면 얼마인가",
            rule="가격을 상품 용량으로 나눠 분류의 기준량(예: 100g)당 가격으로 바꾼다",
            period="브리프의 조사일",
            limits=("용량 정보가 없는 옛 상품은 빠진다", "품질과 브랜드 차이는 반영하지 않는다"),
        ),
        Insight(
            key="chain_position", name="체인 위치(시장 중앙값 대비)", kind="observation",
            answers=("sourcing",), requires="체인 3곳 이상 가격이 있는 상품", source="AN-0009",
            question="이 체인은 시장보다 얼마나 비싼가 싼가",
            rule="체인 3곳 이상 가격이 있는 상품마다 (체인 가격 ÷ 체인 간 중앙값)의"
            " 로그를 내 평균한 위치 지수",
            period="브리프의 조사일",
            limits=(
                "2주 사이에 ±2%p 밖으로 나가는 일이 23%라 수치를 약속하지 않는다(AN-0009 D2)",
                "조사일마다 비교하는 상품 묶음이 조금씩 다르다",
            ),
        ),
        Insight(
            key="price_change", name="이전 조사보다 오른 가격", kind="observation",
            answers=("watch",), requires="이전 조사에 같은 체인 가격", source="ADR-0021",
            question="지난 조사보다 오른 가격은 무엇인가",
            rule="같은 체인의 이전 조사 가격과 비교",
            period="브리프 조사일과 그 직전 조사",
            limits=(
                "오른 가격이 유지된다는 뜻은 아니다."
                " 5% 인상의 유지율은 69.1%로 기준에 못 미쳤다(AN-0008 C4)",
                GAP,
            ),
        ),
    )
}  # fmt: skip
