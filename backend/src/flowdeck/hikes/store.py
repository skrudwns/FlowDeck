"""기사 레코드 → 발표(price_hikes). 같은 회사의 시행일이 10일 안이면 같은 발표로 묶는다.

마트와 편의점 적용일이 다르게 보도되는 일이 많아서다(CJ제일제당 2026-07: 마트 30일, 편의점 1일).
"""

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from flowdeck.hikes.extract import match_goods
from flowdeck.hikes.records import JOB
from flowdeck.models import PriceHike, PriceProduct, RecordRun
from flowdeck.records.runner import PASSED_VERDICTS

SAME_WINDOW = timedelta(days=10)
# 시행일이 기사 날짜보다 이만큼 앞서면 지난 인상을 다시 언급한 기사다. 새 발표로 만들지 않는다
# (2026-12-04 기사가 9월 동원F&B 인상을 언급). 이미 있는 발표에 기사 주소만 더한다
PAST_MENTION = timedelta(days=14)


def _products(session: Session) -> dict[str, str]:
    return dict(session.execute(select(PriceProduct.good_id, PriceProduct.name)).all())


def _find(session: Session, company: str, effective: date) -> PriceHike | None:
    return session.scalars(
        select(PriceHike).where(
            PriceHike.company == company,
            PriceHike.effective_date >= effective - SAME_WINDOW,
            PriceHike.effective_date <= effective + SAME_WINDOW,
        )
    ).first()


@dataclass
class SyncReport:
    articles: int = 0
    new: int = 0
    updated: int = 0


def add_articles(session: Session, rows: list[dict], run_id: int | None = None) -> SyncReport:
    """회사와 시행일을 뽑은 인상 기사만 발표로 넣는다."""
    report = SyncReport()
    products = _products(session)
    for row in rows:
        if not (row.get("hike") and row.get("company") and row.get("effective")):
            continue
        report.articles += 1
        effective = date.fromisoformat(row["effective"])
        exact = row.get("effective_exact") is not False
        announced = datetime.fromisoformat(row["published"]).date()
        text = f"{row['title']}. {row.get('description') or ''}"
        goods = match_goods(text, row["company"], products)
        hike = _find(session, row["company"], effective)
        if hike is None and effective < announced - PAST_MENTION:
            continue
        if hike is None:
            hike = PriceHike(
                company=row["company"],
                effective_date=effective,
                effective_exact=exact,
                announced_date=announced,
                avg_rise=row.get("avg_rise"),
                title=row["title"],
                links=[row["link"]],
                good_ids=goods,
                origin="news",
                first_run_id=run_id,
            )
            session.add(hike)
            session.flush()
            report.new += 1
            continue
        if row["link"] in (hike.links or []):
            continue
        hike.links = [*(hike.links or []), row["link"]]
        hike.good_ids = sorted(set(hike.good_ids or []) | set(goods), key=int)
        if announced < hike.announced_date:
            hike.announced_date, hike.title = announced, row["title"]
        # 날짜가 나온 기사가 어림한 날보다 우선한다
        if exact and not hike.effective_exact:
            hike.effective_date, hike.effective_exact = effective, True
        elif exact == hike.effective_exact:
            hike.effective_date = min(hike.effective_date, effective)
        if hike.avg_rise is None:
            hike.avg_rise = row.get("avg_rise")
        report.updated += 1
    return report


def sync_run(session: Session, run: RecordRun) -> SyncReport:
    if run.job != JOB or run.verdict not in PASSED_VERDICTS:
        return SyncReport()
    report = add_articles(session, [r.data for r in run.records], run.id)
    session.commit()
    return report


def sync_all(session: Session) -> SyncReport:
    total = SyncReport()
    runs = session.scalars(
        select(RecordRun).where(RecordRun.job == JOB).order_by(RecordRun.id)
    ).all()
    for run in runs:
        r = sync_run(session, run)
        total.articles += r.articles
        total.new += r.new
        total.updated += r.updated
    return total


def import_csv(session: Session, path: Path) -> int:
    """AN-0011에서 손으로 모은 발표 목록을 넣는다 (origin=manual). 이미 있는 발표는 건너뛴다."""
    added = 0
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            effective = date.fromisoformat(row["effective"])
            if _find(session, row["company"], effective) is not None:
                continue
            session.add(
                PriceHike(
                    company=row["company"],
                    effective_date=effective,
                    announced_date=date.fromisoformat(row["announced"]),
                    avg_rise=float(row["avg_rise"]) if row["avg_rise"] else None,
                    title=row["scope"],
                    links=[row["source"]],
                    good_ids=[g for g in row["good_ids"].split(";") if g],
                    origin="manual",
                )
            )
            session.flush()
            added += 1
    session.commit()
    return added


def recent(session: Session, since: date) -> list[PriceHike]:
    return list(
        session.scalars(
            select(PriceHike)
            .where(PriceHike.effective_date >= since)
            .order_by(PriceHike.effective_date, PriceHike.company)
        )
    )
