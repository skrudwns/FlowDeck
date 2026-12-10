"""API 응답 형식. DB 모델을 그대로 내보내지 않는다 (ADR-0008)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class _FromORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LatestResult(_FromORM):
    """상품의 가장 최근 수집 결과. 실패했으면 가격은 비어 있다."""

    snapshot_id: int
    collected_at: datetime
    status: str
    lowest_price: int | None
    offer_count: int | None


class ProductOut(_FromORM):
    id: int
    source: str
    source_product_id: str
    name: str | None
    active: bool
    created_at: datetime
    latest: LatestResult | None = None


class ProductCreate(BaseModel):
    """다나와 상품 추가. 연습 쇼핑몰 상품은 쇼핑몰 목록으로 정해진다 (ADR-0010)."""

    source_product_id: str


class ProductUpdate(BaseModel):
    active: bool


class AuditLogOut(_FromORM):
    id: int
    at: datetime
    actor: str
    action: str
    target: str
    detail: str | None


class PricePoint(_FromORM):
    snapshot_id: int
    collected_at: datetime
    status: str
    lowest_price: int | None
    offer_count: int | None


class SellerOut(_FromORM):
    rank: int
    seller_name: str
    seller_code: str | None
    price: int
    delivery_fee: int | None
    # 품절로 나온 판매처. 최저가와 판매처 수에는 들어가지 않는다 (ADR-0010)
    in_stock: bool
    # 가격 배지 ("최저가", "현금" 등). 현금가는 다나와 최저가 계산에서 빠진다 (#33)
    price_label: str | None


class PriceChangeOut(BaseModel):
    """최저가 수준이 바뀐 시점 (AN-0002 규칙)."""

    at: datetime
    before: int
    after: int
    pct: float


class SellerSignalOut(SellerOut):
    """판매처 가격과 그 위치. 가격만으로 할인 여부를 판정하지 않는다 (AN-0004)."""

    # 다른 판매처(재고 있음, 현금가 제외) 가격 중앙값 대비 %. 비교할 수 없으면 null
    vs_others_pct: float | None
    others_count: int | None
    # 이 판매처 지난 7일 가격 중앙값과 그 대비 %. 기록이 모자라면 null
    usual_price: int | None
    vs_usual_pct: float | None
    usual_points: int | None
    cheaper_than_others: bool
    cheaper_than_usual: bool


class SignalRules(BaseModel):
    change_min_pct: float
    change_persist: int
    cheaper_min_pct: float
    usual_days: int


class ProductSignals(BaseModel):
    rules: SignalRules
    # 기간 안 최저가 변화. 시간 오름차순
    changes: list[PriceChangeOut]
    # 판매처 목록이 있는 가장 최근 수집. 없으면 null과 빈 목록
    sellers_snapshot_id: int | None
    sellers_collected_at: datetime | None
    sellers: list[SellerSignalOut]


class RunOut(_FromORM):
    id: int
    source: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    trigger: str
    products_total: int
    products_succeeded: int
    error_message: str | None


class RunProductResult(_FromORM):
    snapshot_id: int
    product_id: int
    source_product_id: str
    product_name: str | None
    status: str
    http_status: int | None
    lowest_price: int | None
    error_message: str | None


class RunDetail(RunOut):
    results: list[RunProductResult]


class ErrorOut(BaseModel):
    """제어 요청을 받을 수 없을 때. detail에 이유를 담는다."""

    detail: str


# 제어 엔드포인트의 오류 응답 (flowdeck.control.ControlError). OpenAPI 문서와 웹 타입에 들어간다
CONTROL_ERRORS = {400: {"model": ErrorOut}, 404: {"model": ErrorOut}, 409: {"model": ErrorOut}}


class RunRequestOut(_FromORM):
    id: int
    job_id: str
    requested_at: datetime
    # pending / done
    status: str
    run_id: int | None
    dispatched_at: datetime | None
    workflow_run_url: str | None
    dispatch_error: str | None


class JobUpdate(BaseModel):
    """바꿀 값만 보낸다."""

    interval_hours: int | None = None
    enabled: bool | None = None


class JobOut(BaseModel):
    id: str
    name: str
    source: str
    description: str
    schedule: str
    interval_hours: int
    enabled: bool
    # 정기 실행이 꺼져 있으면 비어 있다
    next_run_at: datetime | None
    active_products: int
    last_run: RunOut | None
    pending_request: RunRequestOut | None
    # 지금 수동 실행을 요청할 수 없는 이유. 요청할 수 있으면 비어 있다
    manual_run_blocked: str | None


# ---------- 신뢰도 (ADR-0025) ----------


class InsightOut(BaseModel):
    """카드 목록의 인사이트 하나와 지금 보이는 등급."""

    key: str
    name: str
    label: str  # 관측 / 검증된 예측 / 근거 약한 예측
    question: str
    rate: float | None
    low: float | None
    high: float | None
    baseline: float | None
    signal: str | None
    # 실제 성적 감시 상태 (채점하는 카드만): 정상 / 주의 / 강등 / 채점 전
    monitor: str | None = None


class EvidenceRow(BaseModel):
    field: str
    value: str


class EvidenceOut(BaseModel):
    """근거 카드 한 장. 칸 순서는 마크다운 카드와 같다."""

    key: str
    name: str
    label: str
    rows: list[EvidenceRow]
    limits: list[str]
    source: str


class AnalysisOut(BaseModel):
    """사전 등록 대장의 분석 하나."""

    analysis: str
    title: str
    path: str
    status: str  # 사전 등록 / 사후 / 결과 전 / 규칙 변경 확인 필요
    rules_commit: str | None
    rules_day: str | None
    results_commit: str | None
    results_day: str | None
    acknowledged: list[str]
    unacknowledged: list[str]
    marks: list[str]


class SignalOut(BaseModel):
    """대장의 신호 하나. 떨어진 것도 지우지 않는다."""

    id: str
    name: str
    grade: str
    rate: str
    interval: str
    threshold: str
    baseline: str
    diff: str
    p: str
    multiple_testing: str | None  # 통과 / 못 넘음 / 묶음에 들지 않음(None)
    judged: str
    units: str
    analysis_status: str


class LiveOut(BaseModel):
    """내보낸 카드의 실제 성적 (ADR-0025 5절)."""

    kind: str
    name: str
    briefs: int
    judged: int
    hits: int
    rate: float | None
    interval: list[float] | None  # [하한, 상한], 조사일 10개 이상일 때만
    sequence: list[float] | None  # [하한, 상한], 95% 신뢰 수열
    status: str
    reason: str
    stated_rate: float | None
    backtest: float
    baseline: float
    brier: float | None
    brier_baseline: float | None
    skill: float | None
    # 같은 카드에 단순 규칙을 썼을 때와의 짝 비교 (AN-0014). 짝지은 카드가 없으면 None
    paired: int
    baseline_live: float | None
    paired_diff: float | None
    paired_interval: list[float] | None  # [하한, 상한], 짝지은 조사일 10개 이상일 때만
    paired_sequence: list[float] | None  # [하한, 상한], 차이의 95% 신뢰 수열


class ChangeOut(_FromORM):
    changed_at: datetime
    insight: str
    field: str
    old: str | None
    new: str
    reason: str
    link: str | None


class TrustOut(BaseModel):
    """신뢰도 한눈에: 인사이트, 실제 성적, 사전 등록 대장, 시험한 신호, 다중 검정, 바뀐 기록."""

    insights: list[InsightOut]
    live: list[LiveOut]
    analyses: list[AnalysisOut]
    signals: list[SignalOut]
    totals: dict[str, int]
    fdr_q: float
    fdr_family: int
    fdr_passed: int
    changes: list[ChangeOut]
