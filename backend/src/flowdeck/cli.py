"""수집기 명령어.

uv run flowdeck products add 109680239 122644105
uv run flowdeck products list
uv run flowdeck products deactivate 109680239
uv run flowdeck collect --trigger manual
uv run flowdeck collect --source mockshop --mockshop-url http://127.0.0.1:8020
uv run flowdeck records collect --job mockshop-list --mockshop-url http://127.0.0.1:8020
uv run flowdeck records show --job mockshop-list
uv run flowdeck records accept 42   # 격리된 실행을 받아들이고 건수 기준을 새로 잡기
uv run flowdeck records collect --job chamgagyeok-prices   # 새 조사일이 없으면 건너뜀
uv run flowdeck records collect --job cost-worldbank   # World Bank 원자재 월별 가격 (ADR-0024)
uv run flowdeck records collect --job cost-ecos        # ECOS 환율·물가지수 (ECOS_KEY 필요)
uv run flowdeck costs backfill --since 2000-01-01      # 원가 지표 이력 한 번 채워 넣기
uv run flowdeck costs status
uv run flowdeck brief --out brief.md --csv brief.csv --keyword 라면 우유
uv run flowdeck chamgagyeok backfill --since 2024-11-01   # 이력 한 번 채워 넣기 (ADR-0018)
uv run flowdeck chamgagyeok sync     # 통과한 실행을 관측 테이블로 다시 옮기기
uv run flowdeck chamgagyeok status
uv run flowdeck plan --trigger schedule --github-output "$GITHUB_OUTPUT"
uv run flowdeck openapi ../web/openapi.json
"""

import argparse
import json
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

from flowdeck.brief import (
    cost_pressure,
    dashboard,
    data_status,
    explain,
    scoring,
    subscriptions,
    track_record,
)
from flowdeck.brief.answers import answers_json, brief_answers
from flowdeck.brief.cards import POSITION_LOOKBACK, build_brief
from flowdeck.brief.render import render_csv, render_markdown
from flowdeck.chamgagyeok import observations
from flowdeck.chamgagyeok.client import ChamgagyeokClient
from flowdeck.chamgagyeok.derive import REGULAR_WINDOW
from flowdeck.chamgagyeok.records import CHAINS as CHAMGAGYEOK_CHAINS
from flowdeck.chamgagyeok.records import JOB as CHAMGAGYEOK
from flowdeck.chamgagyeok.records import chamgagyeok_source, recent_survey_dates
from flowdeck.collector import run_collection
from flowdeck.config import get_settings
from flowdeck.control import ControlError, add_danawa_product, set_product_active
from flowdeck.costs import ecos, worldbank
from flowdeck.costs import store as cost_store
from flowdeck.costs.records import ECOS_JOB, WORLDBANK_JOB, ecos_source, worldbank_source
from flowdeck.danawa import SOURCE, danawa_source
from flowdeck.danawa.client import DanawaClient
from flowdeck.db import make_engine, make_session_factory
from flowdeck.jobs import job_for_source
from flowdeck.mockshop import SOURCE as MOCKSHOP
from flowdeck.mockshop import mockshop_source
from flowdeck.mockshop.client import DEFAULT_BASE_URL as DEFAULT_MOCKSHOP_URL
from flowdeck.mockshop.client import MockShopClient
from flowdeck.mockshop.records import JOB as MOCKSHOP_LIST
from flowdeck.mockshop.records import mockshop_list_source
from flowdeck.models import Product, RecordRun
from flowdeck.monitor import evaluate_run, send_ping, send_signal
from flowdeck.records.alerts import decide
from flowdeck.records.review import accept_run
from flowdeck.records.runner import latest_passed_run, report, run_records
from flowdeck.records.source import RecordSource
from flowdeck.scheduler import KST, plan
from flowdeck.sources import Source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flowdeck")
    commands = parser.add_subparsers(dest="command", required=True)

    products = commands.add_parser("products", help="수집 대상 상품 관리").add_subparsers(
        dest="action", required=True
    )
    add = products.add_parser("add", help="다나와 pcode로 상품 추가 (이미 있으면 다시 활성화)")
    add.add_argument("pcodes", nargs="+")
    products.add_parser("list", help="상품 목록")
    deactivate = products.add_parser("deactivate", help="수집 대상에서 빼기 (기록은 남김)")
    deactivate.add_argument("pcodes", nargs="+")

    collect = commands.add_parser("collect", help="수집 한 번 실행")
    collect.add_argument("--source", choices=[SOURCE, MOCKSHOP], default=SOURCE)
    collect.add_argument("--trigger", choices=["schedule", "manual"], default="manual")
    collect.add_argument("--mockshop-url", default=DEFAULT_MOCKSHOP_URL, help="연습 쇼핑몰 주소")
    collect.add_argument("--delay", type=float, default=3.0, help="요청 사이 간격(초)")

    records = commands.add_parser(
        "records", help="레코드 작업: 수집하고 데이터 점검 (ADR-0015)"
    ).add_subparsers(dest="action", required=True)
    records_collect = records.add_parser("collect", help="레코드 작업 한 번 실행")
    records_collect.add_argument(
        "--job",
        choices=[MOCKSHOP_LIST, CHAMGAGYEOK, WORLDBANK_JOB, ECOS_JOB],
        default=MOCKSHOP_LIST,
    )
    records_collect.add_argument("--trigger", choices=["schedule", "manual"], default="manual")
    records_collect.add_argument(
        "--mockshop-url", default=DEFAULT_MOCKSHOP_URL, help="연습 쇼핑몰 주소"
    )
    records_collect.add_argument("--delay", type=float, default=3.0, help="요청 사이 간격(초)")
    records_show = records.add_parser("show", help="마지막 통과 실행의 레코드")
    records_show.add_argument(
        "--job",
        choices=[MOCKSHOP_LIST, CHAMGAGYEOK, WORLDBANK_JOB, ECOS_JOB],
        default=MOCKSHOP_LIST,
    )
    records_accept = records.add_parser(
        "accept", help="격리된 실행을 확인하고 받아들이기. 그 실행부터 건수 기준을 새로 잡는다"
    )
    records_accept.add_argument("run_id", type=int)

    cg = commands.add_parser(
        "chamgagyeok", help="참가격 관측 테이블: 이력 채워 넣기, 다시 옮기기 (ADR-0018)"
    ).add_subparsers(dest="action", required=True)
    cg_backfill = cg.add_parser("backfill", help="관측 테이블에 없는 과거 조사일 채워 넣기")
    cg_backfill.add_argument("--since", type=date.fromisoformat, required=True)
    cg_backfill.add_argument("--until", type=date.fromisoformat, default=None)
    cg_backfill.add_argument(
        "--max-calls", type=int, default=1500, help="이번 실행 요청 상한 (하루 한도 2,000건)"
    )
    cg.add_parser("sync", help="통과한 참가격 실행을 관측 테이블로 다시 옮기기")
    cg.add_parser("status", help="관측 테이블 요약")

    costs = commands.add_parser(
        "costs", help="원가 지표 시계열: 이력 채워 넣기, 다시 옮기기 (ADR-0024)"
    ).add_subparsers(dest="action", required=True)
    costs_backfill = costs.add_parser("backfill", help="World Bank와 ECOS 이력을 한 번에 채워 넣기")
    costs_backfill.add_argument("--since", type=date.fromisoformat, required=True)
    costs.add_parser("sync", help="통과한 원가 지표 실행을 시계열 테이블로 다시 옮기기")
    costs.add_parser("status", help="원가 지표 시계열 요약")

    brief = commands.add_parser(
        "brief", help="참가격 마지막 통과 실행으로 생필품 가격 브리프 만들기 (AN-0008)"
    )
    brief.add_argument("--out", type=Path, required=True, help="마크다운 파일")
    brief.add_argument("--csv", type=Path, help="상품 전체 표 (CSV)")
    brief.add_argument(
        "--answers", type=Path, help="답 항목 (JSON, ADR-0021). 질문 틀·종류·근거가 붙는다"
    )
    brief.add_argument("--keyword", nargs="*", default=[], help="관심 상품 이름·분류 검색어")
    brief.add_argument("--good", nargs="*", default=[], help="관심 상품 goodId")
    brief.add_argument(
        "--subscriptions",
        type=Path,
        help="구독 설정(*.toml) 디렉터리. 설정마다 맞춤 브리프 (ADR-0021)",
    )
    brief.add_argument(
        "--subscription-out", type=Path, help="맞춤 브리프를 쓸 디렉터리 (--subscriptions와 같이)"
    )
    brief.add_argument(
        "--record",
        action="store_true",
        help="카드를 남기고 지난 카드를 채점한다 (ADR-0020). 정기 실행에서만 켠다",
    )

    plan_cmd = commands.add_parser(
        "plan", help="이번 호출에서 돌 작업 정하기 (수집 워크플로 첫 단계, ADR-0011)"
    )
    plan_cmd.add_argument(
        "--trigger",
        choices=["schedule", "portal", "manual"],
        default="manual",
        help="워크플로를 호출한 쪽: cron-job.org, 포털, GitHub 화면",
    )
    plan_cmd.add_argument(
        "--github-output", type=Path, help="수집 대상별 실행 종류를 적을 GitHub Actions 출력 파일"
    )

    openapi = commands.add_parser(
        "openapi", help="포털 API의 OpenAPI 문서를 파일로 저장 (웹 타입 생성용)"
    )
    openapi.add_argument("out", type=Path)

    trust = commands.add_parser(
        "trust", help="신뢰도: 사전 등록 대장, 근거 카드, 확인 (ADR-0025)"
    ).add_subparsers(dest="action", required=True)
    trust_ledger = trust.add_parser("ledger", help="분석 노트와 git 이력으로 대장 만들기")
    trust_ledger.add_argument("--write", action="store_true", help="docs/analysis/LEDGER.md에 쓰기")
    trust.add_parser("check", help="카드 목록 숫자가 사전 등록된 분석과 맞는지 확인")
    trust_card = trust.add_parser("card", help="인사이트 근거 카드 보기")
    trust_card.add_argument("key", help="카드 목록 키 (예: confirmed)")
    trust_card.add_argument("--live", action="store_true", help="DB의 실제 적중률을 같이 보인다")
    trust.add_parser("changes", help="인사이트의 바뀐 기록 (감시 상태, 되돌림)")
    trust_restore = trust.add_parser(
        "restore", help="자동 강등한 카드를 사람이 확인하고 되돌린다 (ADR-0021)"
    )
    trust_restore.add_argument("key", help="카드 목록 키 (예: confirmed)")
    trust_restore.add_argument("--reason", required=True, help="되돌리는 이유 (기록에 남는다)")
    trust_restore.add_argument("--link", help="근거 링크 (분석 노트, PR 등)")

    args = parser.parse_args(argv)
    if args.command == "openapi":
        return _openapi(args.out)
    if (
        args.command == "trust"
        and args.action in ("ledger", "check", "card")
        and not args.__dict__.get("live")
    ):
        return _trust(args, None)
    configure_logging()
    session_factory = make_session_factory(make_engine())

    if args.command == "plan":
        return _plan(session_factory, args.trigger, args.github_output)
    if args.command == "collect":
        if args.source == MOCKSHOP:
            client = MockShopClient(args.mockshop_url, delay_seconds=args.delay)
            source = mockshop_source(client)
        else:
            client = DanawaClient(delay_seconds=args.delay)
            source = danawa_source(client)
        try:
            return _collect(session_factory, source, args.trigger)
        finally:
            client.close()
    if args.command == "records":
        if args.action == "show":
            return _records_show(session_factory, args.job)
        if args.action == "accept":
            return _records_accept(session_factory, args.run_id)
        if args.job == CHAMGAGYEOK:
            return _chamgagyeok_collect(session_factory, args.trigger)
        if args.job in (WORLDBANK_JOB, ECOS_JOB):
            return _costs_collect(session_factory, args.job, args.trigger)
        client = MockShopClient(args.mockshop_url, delay_seconds=args.delay)
        try:
            return _records_collect(session_factory, mockshop_list_source(client), args.trigger)
        finally:
            client.close()
    if args.command == "chamgagyeok":
        return _chamgagyeok(session_factory, args)
    if args.command == "costs":
        return _costs(session_factory, args)
    if args.command == "trust":
        return _trust(args, session_factory)
    if args.command == "brief":
        return _brief(
            session_factory,
            args.out,
            args.csv,
            args.keyword,
            args.good,
            record=args.record,
            answers_path=args.answers,
            subscriptions_dir=args.subscriptions,
            subscription_out=args.subscription_out,
        )
    if args.action == "add":
        return _add(session_factory, args.pcodes)
    if args.action == "deactivate":
        return _deactivate(session_factory, args.pcodes)
    return _list(session_factory)


def _ping_url(source: str) -> str | None:
    settings = get_settings()
    secret = settings.mockshop_healthcheck_url if source == MOCKSHOP else settings.healthcheck_url
    return secret.get_secret_value() if secret else None


def _plan(session_factory, trigger: str, github_output: Path | None) -> int:
    with session_factory() as session:
        decisions = plan(session, datetime.now(UTC), trigger)

    lines = []
    for d in decisions:
        print(f"{d.job.id}: {d.trigger or '건너뜀'} ({d.reason})")
        lines.append(f"{d.job.source}={d.trigger or ''}")
        if d.trigger is None:
            # 주기를 늘려도 Healthchecks가 "신호 없음"으로 알리지 않게
            # 스케줄러가 돌았다는 신호를 보낸다 (ADR-0011 감시)
            ping_url = _ping_url(d.job.source)
            if ping_url:
                body = f"{d.job.name}: 이번 호출에서 돌지 않음. {d.reason}"
                send_ping(ping_url, ok=True, body=body)
    if github_output:
        with github_output.open("a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    return 0


def _collect(session_factory, source: Source, trigger: str) -> int:
    ping_url = _ping_url(source.name)

    try:
        run = run_collection(
            session_factory, source, trigger=trigger, job_id=job_for_source(source.name).id
        )
    except Exception as e:
        if ping_url:
            send_ping(ping_url, ok=False, body=f"{source.name} 수집 중 예상하지 못한 오류: {e!r}")
        raise

    with session_factory() as session:
        report = evaluate_run(session, run.id)
    print(report.summary)
    print(f"걸린 시간: {run.finished_at - run.started_at}")

    if ping_url:
        sent = send_ping(ping_url, ok=report.ok, body=report.summary)
        kind = "정상" if report.ok else "fail"
        print(f"Healthchecks 신호({kind}): {'보냄' if sent else '전송 실패'}")
    else:
        print("Healthchecks 주소가 없어서 신호를 보내지 않음")

    # 문제가 있으면 GitHub Actions에서도 실패로 보이게 종료 코드 1
    return 0 if report.ok else 1


def _records_ping_url() -> str | None:
    secret = get_settings().records_healthcheck_url
    return secret.get_secret_value() if secret else None


def _records_collect(session_factory, source: RecordSource, trigger: str) -> int:
    ping_url = _records_ping_url()
    try:
        run = run_records(session_factory, source, trigger=trigger)
    except Exception as e:
        if ping_url:
            send_ping(ping_url, ok=False, body=f"{source.job} 수집 중 예상하지 못한 오류: {e!r}")
        raise

    result = report(run)
    # 알림은 문제 구간 단위: 시작에 fail, 진행 중에는 log, 끝나면 success (ADR-0016)
    with session_factory() as session:
        decision = decide(session, session.get(RecordRun, run.id), datetime.now(UTC))
    print(decision.headline)
    print(result.summary)
    if ping_url:
        body = f"{decision.headline}\n{result.summary}"
        sent = send_signal(ping_url, decision.signal, body)
        print(f"Healthchecks 신호({decision.signal}): {'보냄' if sent else '전송 실패'}")
    else:
        print("Healthchecks 주소가 없어서 신호를 보내지 않음")
    # 문제가 있으면 GitHub Actions에서도 실패로 보이게 종료 코드 1
    return 0 if result.ok else 1


def _records_show(session_factory, job: str) -> int:
    with session_factory() as session:
        run = latest_passed_run(session, job)
        if run is None:
            print(f"{job}: 통과한 실행이 없음", file=sys.stderr)
            return 1
        started = run.started_at.astimezone(KST)
        print(f"{job}: run {run.id}, {started:%Y-%m-%d %H:%M} 한국 시간, {run.record_count}건")
        for record in run.records:
            print(json.dumps(record.data, ensure_ascii=False, sort_keys=True))
    return 0


def _records_accept(session_factory, run_id: int) -> int:
    with session_factory() as session:
        try:
            run = accept_run(session, run_id, "cli", datetime.now(UTC))
        except ControlError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"run {run.id} {run.job}: 받아들임. {run.record_count}건부터 건수 기준을 새로 잡는다")
        if run.job == CHAMGAGYEOK:
            print(f"관측 테이블로 옮김: {observations.sync_run(session, run)}건")
        if run.job in (WORLDBANK_JOB, ECOS_JOB):
            print(f"원가 지표 테이블로 옮김: {cost_store.sync_run(session, run)}건")
    return 0


# 요청 주소를 INFO로 남기는 라이브러리. ECOS는 인증키를 주소 경로에, 참가격은 쿼리에 넣으므로
# INFO 로그에 키가 그대로 찍힌다(2026-12-11 로컬 실행에서 확인). 경고 이상만 남긴다
QUIET_LOGGERS = ("httpx", "httpcore")


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


def _ecos_client(max_calls: int = ecos.MAX_CALLS) -> ecos.EcosClient | None:
    key = get_settings().ecos_key
    return ecos.EcosClient(key.get_secret_value(), max_calls=max_calls) if key else None


def _costs_collect(session_factory, job: str, trigger: str) -> int:
    client = None
    if job == ECOS_JOB:
        client = _ecos_client()
        if client is None:
            print("ECOS_KEY가 없음", file=sys.stderr)
            return 1
        source = ecos_source(client)
    else:
        source = worldbank_source()
    try:
        code = _records_collect(session_factory, source, trigger)
        with session_factory() as session:
            run = session.scalars(
                select(RecordRun).where(RecordRun.job == job).order_by(RecordRun.id.desc())
            ).first()
            if run is not None:
                print(f"원가 지표 테이블로 옮김: {cost_store.sync_run(session, run)}건")
        return code
    finally:
        if client is not None:
            print(f"ECOS 요청 {client.calls}건")
            client.close()


def _costs(session_factory, args) -> int:
    if args.action == "status":
        with session_factory() as session:
            print(cost_store.summary(session))
        return 0
    if args.action == "sync":
        with session_factory() as session:
            print(f"옮김: {cost_store.sync_all(session)}건")
            print(cost_store.summary(session))
        return 0
    since = args.since.replace(day=1)
    rows = worldbank.fetch_monthly(since)
    client = _ecos_client(ecos.BACKFILL_MAX_CALLS)
    if client is None:
        print("ECOS_KEY가 없어서 World Bank만 채워 넣음", file=sys.stderr)
    else:
        try:
            # ECOS가 큰 범위를 거절하므로 BACKFILL_YEARS년씩 나눈다
            step = ecos.BACKFILL_YEARS
            start = since
            while start <= date.today():
                end = min(date(start.year + step - 1, 12, 1), date.today())
                rows += ecos.fetch_tables(client, start, end)
                start = date(start.year + step, 1, 1)
        finally:
            print(f"ECOS 요청 {client.calls}건")
            client.close()
    with session_factory() as session:
        count = cost_store.write_rows(session, rows, None, "backfill")
        session.commit()
        print(f"넣음: {count}건")
        print(cost_store.summary(session))
    return 0


def _chamgagyeok_collect(session_factory, trigger: str) -> int:
    secret = get_settings().data_go_kr_key
    if secret is None:
        print("DATA_GO_KR_KEY가 없음", file=sys.stderr)
        return 1
    client = ChamgagyeokClient(secret.get_secret_value())
    try:
        # 조사는 대체로 2주마다라 새 조사일이 없으면 실행을 남기지 않는다
        latest = recent_survey_dates(client, date.today(), count=1)[0]
        latest = f"{latest[:4]}-{latest[4:6]}-{latest[6:]}"
        with session_factory() as session:
            stored = observations.latest_date(session)
        if stored is not None and stored.isoformat() == latest:
            print(f"{CHAMGAGYEOK}: 새 조사일 없음 (마지막 {latest}). 건너뜀")
            return 0
        code = _records_collect(session_factory, chamgagyeok_source(client), trigger)
        with session_factory() as session:
            run = session.scalars(
                select(RecordRun).where(RecordRun.job == CHAMGAGYEOK).order_by(RecordRun.id.desc())
            ).first()
            if run is not None:
                print(f"관측 테이블로 옮김: {observations.sync_run(session, run)}건")
        return code
    finally:
        print(f"참가격 API 요청 {client.calls}건")
        client.close()


def _chamgagyeok(session_factory, args) -> int:
    if args.action == "status":
        with session_factory() as session:
            print(observations.summary(session))
        return 0
    if args.action == "sync":
        with session_factory() as session:
            print(f"옮김: {observations.sync_all(session)}건")
            print(observations.summary(session))
        return 0
    secret = get_settings().data_go_kr_key
    if secret is None:
        print("DATA_GO_KR_KEY가 없음", file=sys.stderr)
        return 1
    client = ChamgagyeokClient(secret.get_secret_value(), max_calls=args.max_calls)
    try:
        with session_factory() as session:
            r = observations.backfill(session, client, args.since, args.until or date.today())
            print(
                f"조사일 {len(r.found)}개 찾음: 새로 넣음 {len(r.written)}개 "
                f"({sum(r.written.values()):,}건), 이미 있음 {len(r.skipped)}개, "
                f"점검에 걸려 뺌 {len(r.rejected)}개"
            )
            for day, reason in r.rejected.items():
                print(f"- {day} 뺌: {reason}")
            if r.stopped:
                print(f"멈춤: {r.stopped}. 다시 돌리면 이어서 한다")
            print(observations.summary(session))
    finally:
        print(f"참가격 API 요청 {client.calls}건")
        client.close()
    return 1 if r.stopped else 0


def _brief(
    session_factory,
    out: Path,
    csv_path: Path | None,
    keywords: list[str],
    goods: list[str],
    record: bool = False,
    answers_path: Path | None = None,
    subscriptions_dir: Path | None = None,
    subscription_out: Path | None = None,
) -> int:
    if (subscriptions_dir is None) != (subscription_out is None):
        print("--subscriptions와 --subscription-out은 같이 준다", file=sys.stderr)
        return 2
    subs = subscriptions.load_dir(subscriptions_dir) if subscriptions_dir else []
    with session_factory() as session:
        # 카드는 마지막 두 조사일, 평소 가격은 최근 REGULAR_WINDOW번 조사(ADR-0019),
        # 체인 위치 변화는 POSITION_LOOKBACK번 전 조사와 비교한다 (AN-0009)
        rows = observations.recent_rows(session, dates=max(REGULAR_WINDOW, POSITION_LOOKBACK + 1))
        if not rows:
            print("관측 테이블이 비어 있음", file=sys.stderr)
            return 1
        label = f"관측 테이블 ({observations.summary(session)})"
        brief = build_brief(rows, CHAMGAGYEOK_CHAINS)
        if record:
            scored = scoring.score_claims(session, CHAMGAGYEOK_CHAINS)
            session.flush()
            live = track_record.live_records(session)
            for change in track_record.record_changes(session, live):
                print(f"감시: {change.insight} {change.old} → {change.new} ({change.reason})")
            # 강등한 카드는 이번 브리프부터 관측으로만 보이지만 기록은 남긴다(ADR-0021).
            # 적중률을 말하지 않았으니 말한 적중률은 비운다
            silent = frozenset(r.kind for r in live if r.downgraded)
            recorded = scoring.record_claims(session, brief, silent, CHAMGAGYEOK_CHAINS)
            session.commit()
            print(f"지난 카드 채점 {scored}건, 이번 카드 새로 남김 {recorded}건")
        live = track_record.live_records(session)
        context = data_status.load_context(session, brief)
        # 원가 압력(AN-0013 S5)은 가격 변동 감시를 보는 구독 설정이 있을 때만 읽는다
        costs = (
            cost_pressure.signals(cost_pressure.load(session))
            if any("watch" in sub.purposes for sub in subs)
            else []
        )
    downgrades = {r.kind: track_record.downgrade_text(r) for r in live if r.downgraded}
    text = render_markdown(brief, label, keywords, goods, live=live, context=context)
    out.write_text(text, encoding="utf-8")
    print(f"저장: {out} (상품 {len(brief.cards)}개, 조사일 {brief.date})")
    if csv_path:
        csv_path.write_text(render_csv(brief), encoding="utf-8")
        print(f"저장: {csv_path}")
    items = brief_answers(brief, downgrades, context) if answers_path or subs else []
    if answers_path:
        answers_path.write_text(answers_json(items), encoding="utf-8")
        print(f"저장: {answers_path} (답 항목 {len(items)}개)")
    if subs:
        subscription_out.mkdir(parents=True, exist_ok=True)
        status = data_status.brief_status(brief, context)
        delayed = data_status.delayed_note(status) if status["timeliness"]["stale"] else None
        source = explain.provenance(brief)["text"]
        for sub in subs:
            picked = subscriptions.select(items, sub)
            missing = subscriptions.unanswered(brief, sub)
            mine = subscriptions.costs_for(brief, sub, costs)
            path = subscription_out / f"{sub.key}.md"
            path.write_text(
                subscriptions.render(sub, picked, brief.date, missing, delayed, source, mine),
                encoding="utf-8",
            )
            # 같은 자료 모형으로 그린 대시보드 한 장 (보내거나 올리는 용도)
            model = subscriptions.view(sub, picked, brief.date, missing, delayed, source, mine)
            (subscription_out / f"{sub.key}.html").write_text(
                dashboard.render_html(model), encoding="utf-8"
            )
            print(f"저장: {path} (+ .html) ({sub.name}, 답 항목 {len(picked)}개)")
    return 0


def _trust(args, session_factory) -> int:
    from flowdeck.brief.catalog import CATALOG
    from flowdeck.trust.card import render_card
    from flowdeck.trust.check import check
    from flowdeck.trust.ledger import (
        LEDGER_JSON_PATH,
        LEDGER_PATH,
        find_root,
        load_ledger,
        render,
        to_json,
    )

    root = find_root()
    if args.action == "ledger":
        notes = load_ledger(root)
        text = render(notes)
        if args.write:
            (root / LEDGER_PATH).write_text(text)
            (root / LEDGER_JSON_PATH).write_text(to_json(notes))
            print(f"{LEDGER_PATH}, {LEDGER_JSON_PATH} 갱신")
        else:
            print(text)
        return 0
    if args.action == "check":
        problems = check(root)
        for problem in problems:
            print(f"- {problem}")
        print("문제 없음" if not problems else f"문제 {len(problems)}개")
        return 1 if problems else 0
    if args.action == "changes":
        with session_factory() as session:
            rows = track_record.changes(session)
        for c in rows:
            link = f" {c.link}" if c.link else ""
            day = f"{c.changed_at:%Y-%m-%d}"
            print(f"{day} {c.insight} {c.field}: {c.old} → {c.new} ({c.reason}){link}")
        print(f"기록 {len(rows)}개")
        return 0
    if args.key not in CATALOG:
        print(f"모르는 카드: {args.key}. 있는 것: {', '.join(CATALOG)}")
        return 2
    if args.action == "restore":
        with session_factory() as session:
            try:
                change = track_record.restore(session, args.key, args.reason, args.link)
            except ValueError as e:
                print(e)
                return 1
            session.commit()
            print(f"{change.insight}: {change.old} → {change.new} ({change.reason})")
        return 0
    live, history = None, None
    if session_factory is not None:
        with session_factory() as session:
            live = next((r for r in track_record.live_records(session) if r.kind == args.key), None)
            history = track_record.changes(session, args.key)
    print(render_card(CATALOG[args.key], load_ledger(root), live, history))
    return 0


def _openapi(out: Path) -> int:
    """서버를 띄우지 않고 앱 정의에서 바로 뽑는다. DB에는 접속하지 않는다."""
    from flowdeck.api.app import create_app

    text = json.dumps(create_app().openapi(), ensure_ascii=False, indent=2) + "\n"
    out.write_text(text, encoding="utf-8")
    print(f"저장: {out}")
    return 0


def _add(session_factory, pcodes: list[str]) -> int:
    """다나와 수집 대상 추가. 포털과 같은 규칙과 변경 이력을 쓴다 (ADR-0011)."""
    now = datetime.now(UTC)
    failed = False
    with session_factory() as session:
        for pcode in pcodes:
            try:
                product = add_danawa_product(session, pcode, "cli", now)
            except ControlError as e:
                print(f"{pcode}: {e}", file=sys.stderr)
                failed = True
                continue
            print(f"수집 대상: {product.source_product_id}")
    return 1 if failed else 0


def _deactivate(session_factory, pcodes: list[str]) -> int:
    now = datetime.now(UTC)
    failed = False
    with session_factory() as session:
        for pcode in pcodes:
            product = session.scalar(
                select(Product).where(Product.source == SOURCE, Product.source_product_id == pcode)
            )
            if product is None:
                print(f"없는 상품: {pcode}", file=sys.stderr)
                failed = True
                continue
            set_product_active(session, product, False, "cli", now)
            print(f"중지: {pcode}")
    return 1 if failed else 0


def _list(session_factory) -> int:
    with session_factory() as session:
        for p in session.scalars(select(Product).order_by(Product.id)):
            print(f"{p.source_product_id}\t{'활성' if p.active else '중지'}\t{p.name or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
