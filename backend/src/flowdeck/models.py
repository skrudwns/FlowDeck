"""수집 데이터와 제어 테이블. 구조와 이유는 docs/adr/0005, 0010, 0011, 0015, 0018, 0020."""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Product(Base):
    """수집 대상 상품."""

    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("source", "source_product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))
    # 다나와는 pcode
    source_product_id: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CollectionRun(Base):
    """수집 실행 한 번."""

    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 수집 대상: danawa / mockshop (ADR-0010)
    source: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # running / success / partial / failed
    status: Mapped[str] = mapped_column(String(20))
    # schedule / manual
    trigger: Mapped[str] = mapped_column(String(20))
    products_total: Mapped[int] = mapped_column(Integer, default=0)
    products_succeeded: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)

    snapshots: Mapped[list["PriceSnapshot"]] = relationship(back_populates="run")


class PriceSnapshot(Base):
    """실행마다 상품별 결과. 실패해도 상태와 원인을 남긴다."""

    __tablename__ = "price_snapshots"
    __table_args__ = (Index("ix_price_snapshots_product_collected", "product_id", "collected_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("collection_runs.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # ok / parse_failed / http_error / blocked / disallowed
    status: Mapped[str] = mapped_column(String(20))
    http_status: Mapped[int | None] = mapped_column(SmallInteger)
    lowest_price: Mapped[int | None] = mapped_column(Integer)
    offer_count: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)

    run: Mapped[CollectionRun] = relationship(back_populates="snapshots")
    product: Mapped[Product] = relationship()
    sellers: Mapped[list["SellerPrice"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan", order_by="SellerPrice.rank"
    )


class SellerPrice(Base):
    """스냅샷의 상위 판매처. 페이지에 나오는 만큼 저장한다 (다나와는 관찰한 최대 10곳)."""

    __tablename__ = "seller_prices"

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("price_snapshots.id", ondelete="CASCADE"), primary_key=True
    )
    rank: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    seller_name: Mapped[str] = mapped_column(Text)
    # 다나와 업체 코드 (예: TH201 = 11번가)
    seller_code: Mapped[str | None] = mapped_column(String(20))
    price: Mapped[int] = mapped_column(Integer)
    delivery_fee: Mapped[int | None] = mapped_column(Integer)
    # 품절로 나온 판매처도 저장한다. 최저가와 판매처 수에는 넣지 않는다 (ADR-0010)
    in_stock: Mapped[bool] = mapped_column(default=True, server_default="true")
    # 가격 옆 배지 ("최저가", "현금" 등). 목록에 현금가가 섞여 있어서 구분한다 (#33)
    price_label: Mapped[str | None] = mapped_column(String(20))

    snapshot: Mapped[PriceSnapshot] = relationship(back_populates="sellers")


class JobSchedule(Base):
    """작업별 주기. 행이 없으면 기본값(매시, 켜짐)으로 본다 (ADR-0011)."""

    __tablename__ = "job_schedules"

    # flowdeck.jobs.JOBS의 id
    job_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    interval_hours: Mapped[int] = mapped_column(SmallInteger)
    enabled: Mapped[bool] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RunRequest(Base):
    """포털에서 들어온 수동 실행 요청. Postgres 테이블을 작업 큐로 쓴다 (ADR-0011)."""

    __tablename__ = "run_requests"
    __table_args__ = (Index("ix_run_requests_job_status", "job_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(String(40))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # pending / done
    status: Mapped[str] = mapped_column(String(20))
    # 이 요청을 처리한 수집 실행
    run_id: Mapped[int | None] = mapped_column(ForeignKey("collection_runs.id"))
    # GitHub Actions 바로 실행 결과. dispatch_error는 바로 실행하지 않은(못한) 이유 문장
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    workflow_run_url: Mapped[str | None] = mapped_column(Text)
    dispatch_error: Mapped[str | None] = mapped_column(Text)


class AuditLog(Base):
    """수집 대상, 주기, 수동 실행 변경 이력. 대상 목록 파일의 git 이력을 대신한다 (ADR-0011)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # portal / cli / migration. 인증이 없어서 사람 대신 경로를 남긴다
    actor: Mapped[str] = mapped_column(String(20))
    # product_added / product_reactivated / product_deactivated / schedule_changed / run_requested /
    # data_fixed (마이그레이션의 데이터 정정) / record_run_accepted (ADR-0016)
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)


class RecordRun(Base):
    """레코드 수집 작업의 실행 한 번 (ADR-0015).

    가격 수집(collection_runs)과 달리 수집기가 돌려준 레코드를 점검하고 통과 여부를 남긴다.
    """

    __tablename__ = "record_runs"
    __table_args__ = (Index("ix_record_runs_job_started", "job", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # 작업 이름 (예: mockshop-list)
    job: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # running / done / failed / blocked
    status: Mapped[str] = mapped_column(String(20))
    # schedule / manual
    trigger: Mapped[str] = mapped_column(String(20))
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    # done일 때만: pass / quarantined / accepted. 격리된 실행의 레코드는 마지막 통과 실행 조회에서
    # 빠진다. accepted는 격리됐다가 사람이 받아들인 실행으로, 통과로 치고 건수 기준을 새로 잡는다
    verdict: Mapped[str | None] = mapped_column(String(20))
    # 점검 결과 목록: [{"name", "passed", "message"}]
    checks: Mapped[list | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)

    records: Mapped[list["Record"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="Record.id"
    )


class Record(Base):
    """수집기가 돌려준 레코드 하나. 항목은 작업마다 달라서 JSONB로 둔다."""

    __tablename__ = "records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("record_runs.id", ondelete="CASCADE"), index=True
    )
    # 작업이 정한 키 필드의 값. 구조가 바뀌어 못 읽으면 비어 있을 수 있다
    key: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONB)

    run: Mapped[RecordRun] = relationship(back_populates="records")


class RecordIncident(Base):
    """레코드 작업의 문제 구간. 알림을 실행마다가 아니라 구간마다 보낸다 (ADR-0016).

    처음 통과하지 못한 실행에서 열고, 연속 통과가 이어지거나 사람이 받아들이면 닫는다.
    작업마다 열린 구간은 하나다.
    """

    __tablename__ = "record_incidents"
    __table_args__ = (Index("ix_record_incidents_job_closed", "job", "closed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job: Mapped[str] = mapped_column(String(40))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opened_run_id: Mapped[int] = mapped_column(ForeignKey("record_runs.id", ondelete="CASCADE"))
    # 처음 실행이 통과하지 못한 이유 (예: "격리: count", "blocked: 차단 응답 429")
    reason: Mapped[str] = mapped_column(Text)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # recovered (연속 통과) / accepted (사람이 받아들임)
    closed_by: Mapped[str | None] = mapped_column(String(20))


class PriceObservation(Base):
    """참가격 가격 관측. (조사일, 점포, 상품)마다 한 행 (ADR-0018).

    레코드 실행은 실행마다 최근 조사일 두 개를 겹쳐 담는다. 통과한 실행(과 처음 한 번 채워 넣은
    이력)을 여기에 합쳐 중복 없는 시계열로 둔다. 같은 관측이 다시 오면 나중 것으로 바꾼다.
    """

    __tablename__ = "price_observations"
    __table_args__ = (
        UniqueConstraint("survey_date", "store_id", "good_id"),
        Index("ix_price_observations_good_date", "good_id", "survey_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    survey_date: Mapped[date] = mapped_column(Date, index=True)
    store_id: Mapped[str] = mapped_column(String(20))
    chain: Mapped[str] = mapped_column(String(40))
    good_id: Mapped[str] = mapped_column(String(20))
    price: Mapped[int] = mapped_column(Integer)
    # 세일 표기. None은 빈칸(모름)
    sale: Mapped[bool | None] = mapped_column(Boolean)
    # 이 값을 마지막으로 쓴 레코드 실행. 처음 채워 넣은 이력은 None
    run_id: Mapped[int | None] = mapped_column(ForeignKey("record_runs.id", ondelete="SET NULL"))
    # run / backfill
    origin: Mapped[str] = mapped_column(String(20))


class PriceProduct(Base):
    """참가격 상품 정보. 이름, 분류, 용량 (ADR-0018)."""

    __tablename__ = "price_products"

    good_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    # 총 용량과 단위 (예: 1000, G). 단위가격 계산에 쓴다
    total_amount: Mapped[float | None] = mapped_column(Float)
    total_unit: Mapped[str | None] = mapped_column(String(10))
    # 참가격이 단위가격을 매기는 기준 (예: 100, G)
    base_amount: Mapped[float | None] = mapped_column(Float)
    base_unit: Mapped[str | None] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BriefClaim(Base):
    """브리프가 내보낸 카드 하나. 다음 조사일이 들어오면 맞았는지 채점한다 (ADR-0020).

    같은 조사일 브리프를 여러 번 만들어도 카드는 한 번만 남는다.
    """

    __tablename__ = "brief_claims"
    __table_args__ = (UniqueConstraint("survey_date", "good_id", "kind"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # 브리프의 조사일
    survey_date: Mapped[date] = mapped_column(Date, index=True)
    good_id: Mapped[str] = mapped_column(String(20))
    # confirmed (두 조사 연속 최저가) / current (이번 조사 최저가)
    kind: Mapped[str] = mapped_column(String(20))
    # 이름 붙인 체인들, "·"로 잇는다
    chains: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 채점에 쓴 다음 조사일. None이면 아직 채점 전
    scored_date: Mapped[date | None] = mapped_column(Date)
    # True/False. 채점했지만 판정할 수 없으면(체인 가격이 빠짐) None
    hit: Mapped[bool | None] = mapped_column(Boolean)
    # 내보낼 때 말한 적중률과 카드 목록 판 (ADR-0025 5절). 이 열이 생기기 전 카드는 None
    stated_rate: Mapped[float | None] = mapped_column(Float)
    catalog_version: Mapped[str | None] = mapped_column(String(16))
    # 같은 상품에 단순 규칙('가장 자주 최저가였던 체인')이 이름 붙였을 체인과 그 판정 (AN-0014).
    # 같은 카드로 짝지어 실제 기간에도 단순 규칙보다 나은지 본다. 이 열이 생기기 전 카드는 None
    baseline_chains: Mapped[str | None] = mapped_column(Text)
    baseline_hit: Mapped[bool | None] = mapped_column(Boolean)


class InsightChange(Base):
    """인사이트의 바뀐 기록 (ADR-0025 7절). 감시 상태(정상/주의/강등), 복귀 등을 남긴다.

    지우지 않는다. 근거 카드와 공개 페이지가 읽는다.
    """

    __tablename__ = "insight_changes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    insight: Mapped[str] = mapped_column(String(40), index=True)
    # 무엇이 바뀌었나: status 등
    field: Mapped[str] = mapped_column(String(40))
    old: Mapped[str | None] = mapped_column(Text)
    new: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    # 근거 링크 (분석 노트, 커밋, PR 등). 감시가 남긴 기록은 비어 있다
    link: Mapped[str | None] = mapped_column(Text)


class CostSeries(Base):
    """원가 지표 월별 시계열 (ADR-0024). (출처, 계열, 월)마다 한 행.

    출처: worldbank(원자재 가격, 달러), ecos(환율, 소비자·수입·생산자물가지수).
    계열: World Bank는 원자재 이름, ECOS는 "통계표:항목코드".
    """

    __tablename__ = "cost_series"
    __table_args__ = (PrimaryKeyConstraint("source", "series", "period"),)

    source: Mapped[str] = mapped_column(String(20))
    series: Mapped[str] = mapped_column(String(80))
    # 그달 1일
    period: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(String(40))
    value: Mapped[float] = mapped_column(Float)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("record_runs.id", ondelete="SET NULL"))
    # run(레코드 실행) 또는 backfill(처음 채워 넣기)
    origin: Mapped[str] = mapped_column(String(20))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
