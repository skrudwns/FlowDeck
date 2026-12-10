from datetime import UTC, date, datetime, timedelta

import httpx
from sqlalchemy import select

from flowdeck.chamgagyeok import observations
from flowdeck.chamgagyeok.client import ChamgagyeokClient
from flowdeck.chamgagyeok.records import JOB, STORES
from flowdeck.models import PriceObservation, PriceProduct
from flowdeck.records.runner import run_records
from flowdeck.records.source import Field, RecordSource

T0 = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)


def row(day, store, good, price, sale=None, **extra):
    return {
        "id": f"{day}:{store}:{good}",
        "date": day,
        "store_id": store,
        "chain": STORES[store],
        "good_id": good,
        "name": f"상품{good}",
        "category": "라면",
        "price": price,
        "sale": sale,
        **extra,
    }


def run_with(session_factory, rows, hours=0, job=JOB):
    source = RecordSource(
        job=job,
        key="id",
        fields=(Field("date"), Field("good_id"), Field("price")),
        fetch=lambda: rows,
    )
    return run_records(session_factory, source, now=lambda: T0 + timedelta(hours=hours))


def all_obs(session):
    return {
        (o.survey_date.isoformat(), o.store_id, o.good_id): (o.price, o.sale, o.origin)
        for o in session.scalars(select(PriceObservation))
    }


def test_sync_merges_overlapping_runs(session_factory):
    first = [
        row("2026-11-06", "707", "1", 1000, "N", total_amount=1000.0, total_unit="G"),
        row("2026-11-20", "707", "1", 1100),
    ]
    second = [row("2026-11-20", "707", "1", 1050, "Y"), row("2026-12-04", "707", "1", 990)]
    runs = [run_with(session_factory, first, 0), run_with(session_factory, second, 1)]
    with session_factory() as session:
        for run in runs:
            observations.sync_run(session, session.merge(run))
        obs = all_obs(session)
        assert obs == {
            ("2026-11-06", "707", "1"): (1000, False, "run"),
            ("2026-11-20", "707", "1"): (1050, True, "run"),  # 나중 실행 값
            ("2026-12-04", "707", "1"): (990, None, "run"),
        }
        # 두 번째 실행에는 용량이 없지만 첫 실행 값을 지우지 않는다
        product = session.get(PriceProduct, "1")
        assert (product.total_amount, product.total_unit) == (1000.0, "G")
        # 다시 옮겨도 같다
        assert observations.sync_all(session) == 4
        assert all_obs(session) == obs
        assert observations.latest_date(session) == date(2026, 12, 4)


def test_quarantined_and_other_jobs_are_not_synced(session_factory):
    good = [row("2026-11-20", "707", str(i), 1000) for i in range(10)]
    for h in range(3):
        run_with(session_factory, good, h)
    bad = run_with(session_factory, good[:2], 3)  # 건수 점검에 걸림
    other = run_with(session_factory, good, 4, job="other")
    with session_factory() as session:
        assert session.merge(bad).verdict == "quarantined"
        assert observations.sync_run(session, session.merge(bad)) == 0
        assert observations.sync_run(session, session.merge(other)) == 0
        assert all_obs(session) == {}


def test_recent_rows_reads_last_two_dates(session_factory):
    rows = [row(d, "707", "1", 1000, "Y") for d in ("2026-10-23", "2026-11-06", "2026-11-20")]
    with session_factory() as session:
        observations.write_rows(session, rows, None, "backfill")
        session.commit()
        recent = observations.recent_rows(session)
        assert sorted(r["date"] for r in recent) == ["2026-11-06", "2026-11-20"]
        assert recent[0]["name"] == "상품1" and recent[0]["sale"] == "Y"
        assert "조사일 3개" in observations.summary(session)


# 이력 채워 넣기: 조사일 11-06(정상), 10-23(가격이 모두 빔), 11-20(이미 있음)
SURVEYS = {"20261106", "20261023", "20261120"}


def handler(request: httpx.Request) -> httpx.Response:
    endpoint = request.url.path.rsplit("/", 1)[-1]
    params = request.url.params
    if endpoint == "getProductInfoSvc.do":
        item = "<item><goodId>1</goodId><goodName>라면</goodName><goodTotalCnt>600</goodTotalCnt>"
        item += "<goodTotalDivCode>G</goodTotalDivCode></item>"
        return httpx.Response(200, text=f"<response><result>{item}</result></response>")
    if endpoint == "getStandardInfoSvc.do":
        return httpx.Response(200, text="<response><result/></response>")
    day = params["goodInspectDay"]
    if day not in SURVEYS:
        return httpx.Response(200, text="<response><result/></response>")
    if "goodId" in params:
        return httpx.Response(
            200, text="<response><result><i><goodId>35</goodId></i></result></response>"
        )
    price = "" if day == "20261023" else "3980"
    item = f"<i><goodId>1</goodId><goodPrice>{price}</goodPrice><goodDcYn>N</goodDcYn></i>"
    return httpx.Response(200, text=f"<response><result>{item}</result></response>")


def client(max_calls=200):
    return ChamgagyeokClient(
        "key", delay_seconds=0, transport=httpx.MockTransport(handler), max_calls=max_calls
    )


def test_backfill_fills_missing_dates_and_rejects_empty(session_factory):
    with session_factory() as session:
        observations.write_rows(session, [row("2026-11-20", "707", "1", 1000)], None, "run")
        session.commit()
        report = observations.backfill(session, client(), date(2026, 10, 20), date(2026, 11, 25))
        assert report.written == {"20261106": len(STORES)}
        assert report.skipped == ["20261120"]
        assert list(report.rejected) == ["20261023"]
        assert report.stopped is None
        obs = all_obs(session)
        assert obs[("2026-11-06", "707", "1")] == (3980, False, "backfill")
        assert obs[("2026-11-20", "707", "1")] == (1000, None, "run")  # 있던 값은 그대로
        assert session.get(PriceProduct, "1").total_amount == 600.0


def test_backfill_stops_at_call_cap_and_resumes(session_factory):
    with session_factory() as session:
        # 상품 정보 2건 + 금요일 확인 1건(11-20) + 점포 1곳에서 멈춤
        report = observations.backfill(
            session, client(max_calls=4), date(2026, 11, 1), date(2026, 11, 20)
        )
        assert report.stopped and report.written == {}
        report = observations.backfill(session, client(), date(2026, 11, 1), date(2026, 11, 20))
        assert set(report.written) == {"20261120", "20261106"}
