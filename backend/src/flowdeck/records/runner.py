"""레코드 수집 실행 한 번: 수집 → 점검 → 저장. 판정 규칙은 ADR-0015.

- 차단(403, 429)을 받으면 멈추고 blocked로 남긴다. 우회하지 않는다 (ADR-0004 수집 원칙 5).
- 점검에 걸린 실행은 격리(quarantined)한다. 레코드는 원인을 보려고 남기지만
  latest_passed_run()이 돌려주지 않는다. 내보내기 같은 다음 단계는 통과 실행만 읽는다.
- collect_once()는 DB 없이 돈다. 분석 노트(AN-0006)에서 같은 판정을 시간마다 돌려 본다.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from flowdeck.models import Record, RecordRun
from flowdeck.polite_http import Blocked, DisallowedByRobots
from flowdeck.records.checks import HISTORY_RUNS, CheckResult, run_checks
from flowdeck.records.source import FetchError, RecordSource, Row

log = logging.getLogger(__name__)

# 건수 기준과 마지막 통과 실행에 쓰는 판정. accepted는 격리됐다가 사람이 받아들인 실행
PASSED_VERDICTS = ("pass", "accepted")


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Outcome:
    # done / failed / blocked
    status: str
    rows: list[Row] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    error_message: str | None = None

    @property
    def verdict(self) -> str | None:
        if self.status != "done":
            return None
        return "pass" if all(c.passed for c in self.checks) else "quarantined"


def collect_once(source: RecordSource, history: Sequence[int]) -> Outcome:
    """history: 최근 통과 실행의 레코드 수 (최근 것부터)."""
    try:
        rows = source.fetch()
    except Blocked as e:
        return Outcome("blocked", error_message=f"{e}. 수집을 멈춤")
    except DisallowedByRobots as e:
        return Outcome("failed", error_message=f"robots.txt가 막은 경로: {e}")
    except (httpx.HTTPError, FetchError) as e:
        return Outcome("failed", error_message=f"요청 실패: {e}")
    return Outcome("done", rows=rows, checks=run_checks(rows, source.fields, history))


def baseline_start(session: Session, job: str, before: datetime) -> datetime | None:
    """건수 기준을 새로 잡은 시각: 가장 최근에 받아들인(accepted) 실행의 시작 시각."""
    return session.scalar(
        select(RecordRun.started_at)
        .where(RecordRun.job == job, RecordRun.verdict == "accepted", RecordRun.started_at < before)
        .order_by(RecordRun.started_at.desc())
        .limit(1)
    )


def recent_passed_counts(session: Session, job: str, before: datetime) -> list[int]:
    """최근 통과 실행의 레코드 수. 받아들인 실행이 있으면 그 실행부터만 센다 (ADR-0016)."""
    query = (
        select(RecordRun.record_count)
        .where(
            RecordRun.job == job,
            RecordRun.verdict.in_(PASSED_VERDICTS),
            RecordRun.started_at < before,
        )
        .order_by(RecordRun.started_at.desc())
        .limit(HISTORY_RUNS)
    )
    start = baseline_start(session, job, before)
    if start is not None:
        query = query.where(RecordRun.started_at >= start)
    return list(session.scalars(query))


def latest_passed_run(session: Session, job: str) -> RecordRun | None:
    return session.scalar(
        select(RecordRun)
        .where(RecordRun.job == job, RecordRun.verdict.in_(PASSED_VERDICTS))
        .order_by(RecordRun.started_at.desc())
        .limit(1)
    )


def run_records(
    session_factory: sessionmaker[Session],
    source: RecordSource,
    trigger: str = "schedule",
    now: Callable[[], datetime] = utc_now,
) -> RecordRun:
    with session_factory() as session:
        run = RecordRun(job=source.job, started_at=now(), status="running", trigger=trigger)
        session.add(run)
        session.commit()

        try:
            history = recent_passed_counts(session, source.job, run.started_at)
            outcome = collect_once(source, history)
        except Exception as e:
            # 예상 못 한 오류라도 실행 기록이 running으로 남지 않게 닫는다
            session.rollback()
            run.status = "failed"
            run.error_message = f"예상하지 못한 오류: {e!r}"
            run.finished_at = now()
            session.commit()
            raise

        run.status = outcome.status
        run.error_message = outcome.error_message
        run.record_count = len(outcome.rows)
        run.verdict = outcome.verdict
        run.checks = [c.as_dict() for c in outcome.checks] or None
        run.records = [_record(source, row) for row in outcome.rows]
        run.finished_at = now()
        session.commit()
        if run.verdict != "pass":
            log.warning("%s run %s: %s %s", source.job, run.id, run.status, run.verdict)
        return run


def _record(source: RecordSource, row: Row) -> Record:
    key = row.get(source.key)
    return Record(key=None if key is None else str(key), data=row)


@dataclass(frozen=True)
class RunReport:
    ok: bool
    summary: str


def report(run: RecordRun) -> RunReport:
    """Healthchecks 신호 본문. 통과가 아니면 fail 신호를 보낸다."""
    lines = [f"run {run.id} {run.job}: {run.status}, {run.verdict or '-'}, {run.record_count}건"]
    if run.error_message:
        lines.append(f"실행 메시지: {run.error_message}")
    for check in run.checks or []:
        mark = "통과" if check["passed"] else "걸림"
        lines.append(f"- {check['name']} {mark}: {check['message']}")
    if run.verdict == "quarantined":
        lines.append("격리: 이 실행의 레코드는 통과 실행으로 쓰지 않음")
    return RunReport(ok=run.verdict == "pass", summary="\n".join(lines))
