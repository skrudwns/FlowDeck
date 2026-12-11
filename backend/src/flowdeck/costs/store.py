"""원가 지표 시계열 테이블 (`cost_series`). (출처, 계열, 월)마다 한 행.

통과하거나 받아들인 실행만 옮긴다. 같은 (출처, 계열, 월)이 다시 오면 나중 값으로 바꾼다.
값이 빈 행(자료가 아직 없는 달)은 넣지 않는다.
"""

from collections.abc import Iterable
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from flowdeck.costs.records import JOBS
from flowdeck.models import CostSeries, RecordRun
from flowdeck.records.runner import PASSED_VERDICTS
from flowdeck.records.source import Row

CHUNK = 5000


def write_rows(session: Session, rows: Iterable[Row], run_id: int | None, origin: str) -> int:
    values: dict[tuple, dict] = {}
    for r in rows:
        if r.get("value") is None or not r.get("series") or not r.get("period"):
            continue
        period = date.fromisoformat(f"{r['period']}-01")
        values[(r["source"], r["series"], period)] = {
            "source": r["source"],
            "series": r["series"],
            "period": period,
            "name": r.get("name") or r["series"],
            "unit": r.get("unit"),
            "value": float(r["value"]),
            "run_id": run_id,
            "origin": origin,
        }
    items = list(values.values())
    for i in range(0, len(items), CHUNK):
        stmt = insert(CostSeries).values(items[i : i + CHUNK])
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=["source", "series", "period"],
                set_={
                    **{c: stmt.excluded[c] for c in ("name", "unit", "value", "run_id", "origin")},
                    "updated_at": func.now(),
                },
            )
        )
    return len(items)


def sync_run(session: Session, run: RecordRun) -> int:
    if run.job not in JOBS or run.verdict not in PASSED_VERDICTS:
        return 0
    count = write_rows(session, (r.data for r in run.records), run.id, "run")
    session.commit()
    return count


def sync_all(session: Session) -> int:
    runs = session.scalars(
        select(RecordRun)
        .where(RecordRun.job.in_(JOBS), RecordRun.verdict.in_(PASSED_VERDICTS))
        .order_by(RecordRun.started_at)
    ).all()
    return sum(sync_run(session, run) for run in runs)


def summary(session: Session) -> str:
    rows = session.execute(
        select(
            CostSeries.source,
            func.count(func.distinct(CostSeries.series)),
            func.min(CostSeries.period),
            func.max(CostSeries.period),
            func.count(),
        ).group_by(CostSeries.source)
    ).all()
    if not rows:
        return "원가 지표: 없음"
    return "\n".join(
        f"{src}: 계열 {n}개, {lo:%Y-%m} ~ {hi:%Y-%m}, {count}행" for src, n, lo, hi, count in rows
    )
