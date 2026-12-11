"""참가격 관측 테이블: 통과한 레코드 실행과 처음 채워 넣은 이력을 중복 없는 시계열로 (ADR-0018).

- 통과(pass)하거나 받아들인(accepted) 실행만 옮긴다. 격리된 실행은 옮기지 않는다.
- 같은 (조사일, 점포, 상품)이 다시 오면 나중 값으로 바꾼다. 참가격이 값을 고쳐 올리는 경우를 따른다.
- 이력 채워 넣기는 조사일마다 레코드 작업과 같은 빈 값 점검을 하고, 걸리면 그 조사일을 넣지 않는다.
"""

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from flowdeck.chamgagyeok.client import ChamgagyeokClient
from flowdeck.chamgagyeok.records import (
    JOB,
    PROBE_GOOD,
    STORES,
    chamgagyeok_source,
    price_rows,
    product_info,
)
from flowdeck.models import PriceObservation, PriceProduct, RecordRun
from flowdeck.records.checks import check_required
from flowdeck.records.runner import PASSED_VERDICTS
from flowdeck.records.source import FetchError, Row

log = logging.getLogger(__name__)
# 한 번에 넣는 행 수. Postgres 파라미터 한도(65,535)를 넘지 않게
CHUNK = 2000


def _sale(value: Any) -> bool | None:
    return {"Y": True, "N": False}.get(value)


def write_rows(session: Session, rows: Iterable[Row], run_id: int | None, origin: str) -> int:
    """관측과 상품을 넣거나 바꾼다. 넣은 관측 수를 돌려준다. 커밋은 부르는 쪽이 한다."""
    observations: dict[tuple, dict] = {}
    products: dict[str, dict] = {}
    for r in rows:
        if r.get("price") is None or not r.get("good_id") or not r.get("date"):
            continue
        key = (r["date"], r["store_id"], r["good_id"])
        observations[key] = {
            "survey_date": date.fromisoformat(r["date"]),
            "store_id": r["store_id"],
            "chain": r["chain"],
            "good_id": r["good_id"],
            "price": int(r["price"]),
            "sale": _sale(r.get("sale")),
            "run_id": run_id,
            "origin": origin,
        }
        if r.get("name"):
            product = products.setdefault(r["good_id"], {"good_id": r["good_id"]})
            # 같은 상품이 여러 행에 나오면 빈 값이 아닌 것을 남긴다
            for k in ("name", "category", "total_amount", "total_unit", "base_amount", "base_unit"):
                if r.get(k) is not None or k not in product:
                    product[k] = r.get(k)

    values = list(observations.values())
    for i in range(0, len(values), CHUNK):
        stmt = insert(PriceObservation).values(values[i : i + CHUNK])
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["survey_date", "store_id", "good_id"],
                set_={c: stmt.excluded[c] for c in ("chain", "price", "sale", "run_id", "origin")},
            )
        )
    items = list(products.values())
    for i in range(0, len(items), CHUNK):
        stmt = insert(PriceProduct).values(items[i : i + CHUNK])
        # 이전 실행의 레코드에 용량이 없으면(ADR-0018 전) 있는 값을 지우지 않는다
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["good_id"],
                set_={
                    "name": stmt.excluded.name,
                    "category": stmt.excluded.category,
                    "total_amount": func.coalesce(
                        stmt.excluded.total_amount, PriceProduct.total_amount
                    ),
                    "total_unit": func.coalesce(stmt.excluded.total_unit, PriceProduct.total_unit),
                    "base_amount": func.coalesce(
                        stmt.excluded.base_amount, PriceProduct.base_amount
                    ),
                    "base_unit": func.coalesce(stmt.excluded.base_unit, PriceProduct.base_unit),
                    "updated_at": func.now(),
                },
            )
        )
    return len(values)


def sync_run(session: Session, run: RecordRun) -> int:
    """통과한 참가격 실행을 관측 테이블로. 다른 작업이나 통과하지 못한 실행은 0."""
    if run.job != JOB or run.verdict not in PASSED_VERDICTS:
        return 0
    count = write_rows(session, (r.data for r in run.records), run.id, "run")
    session.commit()
    return count


def sync_all(session: Session) -> int:
    """통과한 참가격 실행을 오래된 것부터 모두 다시 옮긴다. 여러 번 돌려도 결과가 같다."""
    runs = session.scalars(
        select(RecordRun)
        .where(RecordRun.job == JOB, RecordRun.verdict.in_(PASSED_VERDICTS))
        .order_by(RecordRun.started_at)
    ).all()
    return sum(sync_run(session, run) for run in runs)


def stored_dates(session: Session) -> set[date]:
    return set(session.scalars(select(PriceObservation.survey_date).distinct()))


def latest_date(session: Session) -> date | None:
    return session.scalar(select(func.max(PriceObservation.survey_date)))


@dataclass
class BackfillReport:
    found: list[str] = field(default_factory=list)
    written: dict[str, int] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)
    rejected: dict[str, str] = field(default_factory=dict)
    calls: int = 0
    stopped: str | None = None


def backfill(
    session: Session, client: ChamgagyeokClient, since: date, until: date
) -> BackfillReport:
    """since ~ until의 금요일마다 조사일인지 보고, 관측 테이블에 없는 조사일을 채워 넣는다.

    조사일마다 커밋한다. 요청 한도에 닿아 멈춰도 다시 돌리면 이어서 한다.
    """
    report = BackfillReport()
    have = {d.strftime("%Y%m%d") for d in stored_dates(session)}
    fields = chamgagyeok_source(client).fields
    try:
        products = product_info(client)
        friday = until - timedelta(days=(until.weekday() - 4) % 7)
        while friday >= since:
            day = friday.strftime("%Y%m%d")
            friday -= timedelta(weeks=1)
            if day in have:
                report.found.append(day)
                report.skipped.append(day)
                continue
            if not client.rows("getProductPriceInfoSvc", goodInspectDay=day, goodId=PROBE_GOOD):
                continue
            report.found.append(day)
            rows = price_rows(client, day, products)
            failed = [c for c in check_required(rows, fields) if not c.passed]
            if not rows or failed:
                reason = "0건" if not rows else ", ".join(c.message for c in failed)
                report.rejected[day] = reason
                log.warning("조사일 %s 넣지 않음: %s", day, reason)
                continue
            report.written[day] = write_rows(session, rows, None, "backfill")
            session.commit()
    except FetchError as e:
        report.stopped = str(e)
    report.calls = client.calls
    return report


def recent_rows(session: Session, dates: int = 2) -> list[dict[str, Any]]:
    """최근 조사일 dates개의 관측을 브리프가 읽는 레코드 모양으로 (용량 포함)."""
    days = session.scalars(
        select(PriceObservation.survey_date)
        .distinct()
        .order_by(PriceObservation.survey_date.desc())
        .limit(dates)
    ).all()
    rows = session.execute(
        select(PriceObservation, PriceProduct)
        .outerjoin(PriceProduct, PriceProduct.good_id == PriceObservation.good_id)
        .where(PriceObservation.survey_date.in_(days))
    ).all()
    return [
        {
            "date": o.survey_date.isoformat(),
            "store_id": o.store_id,
            "chain": o.chain,
            "good_id": o.good_id,
            "name": p.name if p else None,
            "category": p.category if p else None,
            "price": o.price,
            "sale": {True: "Y", False: "N"}.get(o.sale),
            "run_id": o.run_id,
            "total_amount": p.total_amount if p else None,
            "total_unit": p.total_unit if p else None,
            "base_amount": p.base_amount if p else None,
            "base_unit": p.base_unit if p else None,
        }
        for o, p in rows
    ]


def summary(session: Session) -> str:
    dates = session.scalar(select(func.count(func.distinct(PriceObservation.survey_date))))
    count = session.scalar(select(func.count()).select_from(PriceObservation))
    first = session.scalar(select(func.min(PriceObservation.survey_date)))
    last = latest_date(session)
    goods = session.scalar(select(func.count(func.distinct(PriceObservation.good_id))))
    stores = len(STORES)
    return f"관측 {count:,}건, 조사일 {dates}개 ({first} ~ {last}), 상품 {goods}개, 점포 {stores}곳"
