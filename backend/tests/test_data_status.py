from datetime import UTC, date, datetime

from flowdeck.brief.answers import brief_answers
from flowdeck.brief.cards import build_brief
from flowdeck.brief.catalog import CATALOG_VERSION
from flowdeck.brief.data_status import DataContext, RunCheck, load_context
from flowdeck.brief.render import render_markdown
from flowdeck.chamgagyeok import observations
from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.models import RecordRun

A, B, C = CHAINS[:3]
STORE = {A: "s1", B: "s2", C: "s3"}
DATES = (date(2026, 10, 23), date(2026, 11, 6), date(2026, 11, 20))


def obs(day, good, prices, run_id=None):
    return [
        {"date": day, "store_id": STORE[ch], "chain": ch, "good_id": good, "name": f"상품{good}",
         "price": p, "run_id": run_id}
        for ch, p in prices.items()
    ]  # fmt: skip


def _rows(run_id=None):
    return (
        obs("2026-11-06", "1", {A: 900, B: 1000, C: 1100})
        + obs("2026-11-20", "1", {A: 900, B: 1000, C: 1100}, run_id)
        + obs("2026-11-20", "2", {A: 500}, run_id)  # 체인 하나뿐: 카드 없음
    )


def _ctx(today, **kw):
    return DataContext(today=today, survey_dates=DATES, **kw)


def test_brief_counts():
    brief = build_brief(_rows(), CHAINS)
    assert (brief.chains_priced, brief.stores_priced, brief.goods_priced) == (3, 3, 2)
    assert len(brief.cards) == 1


def test_fresh_data_status():
    brief = build_brief(_rows(), CHAINS)
    items = brief_answers(brief, context=_ctx(date(2026, 11, 27)))
    item = next(i for i in items if i.insight == "confirmed")
    s = item.status
    assert s["timeliness"]["age_days"] == 7 and not s["timeliness"]["stale"]
    assert s["timeliness"]["next_expected"] == "2026-12-04"
    assert "다음 조사 예상 2026-12-04(최근 조사 간격 14일 기준)" in s["timeliness"]["text"]
    assert s["accuracy"]["text"] == "처음 채워 넣은 이력 자료다. 수집 실행의 자료 검사 기록이 없다"
    assert s["completeness"]["text"] == "이 상품은 체인 3곳, 점포 3곳 가격으로 계산했다"
    assert s["comparability"]["changes"][0]["date"] == CATALOG_VERSION
    assert "공공누리 제1유형" in s["clarity"]["text"]
    assert not s["delayed"] and not item.evidence.startswith("자료 지연")
    assert not s["timeliness"]["overdue"] and "예상일이 지났" not in s["timeliness"]["text"]
    assert item.to_dict()["status"]["timeliness"]["age_days"] == 7
    # 상품 단위가 아닌 답은 브리프 전체 크기를 쓴다
    chain = next(i for i in items if "good_id" not in i.target)
    assert chain.status["completeness"]["goods"] == 2
    # 자료 상태를 주지 않으면 붙이지 않는다
    assert brief_answers(brief)[0].status == {}


def test_stale_marks_predictions_only():
    brief = build_brief(_rows(), CHAINS)
    stale = _ctx(date(2026, 12, 20))
    items = brief_answers(brief, context=stale)
    confirmed = next(i for i in items if i.insight == "confirmed")
    assert confirmed.status["delayed"] and confirmed.status["timeliness"]["overdue"]
    assert "예상일이 지났는데 새 조사 자료가 아직 없다" in confirmed.status["timeliness"]["text"]
    assert confirmed.evidence.startswith("자료 지연(마지막 조사일 30일 전). ")
    observed = next(i for i in items if i.insight == "chain_prices")
    assert not observed.status["delayed"] and not observed.evidence.startswith("자료 지연")

    text = render_markdown(brief, "x", context=stale)
    assert "**자료 지연: 마지막 조사일이 30일 전이다. 적중률을 그대로 믿기 어렵다.**" in text
    assert "## 자료 상태" in text
    assert "- 시의성: 기준일 2026-11-20, 오늘까지 30일" in text
    assert "- **확인됨**: 두 조사 연속 가장 싼 체인. 자료 지연(마지막 조사일 30일 전)." in text
    fresh = render_markdown(brief, "x", context=_ctx(date(2026, 11, 27)))
    assert "자료 지연" not in fresh
    assert "## 자료 상태" not in render_markdown(brief, "x")


def test_accuracy_and_changes():
    brief = build_brief(_rows(run_id=7), CHAINS)
    assert brief.run_ids == (7,)
    checks = (
        {"name": "count", "passed": True, "message": "730건"},
        {"name": "required", "passed": True, "message": "빈 값 없음"},
    )
    ctx = _ctx(
        date(2026, 11, 27),
        runs=(RunCheck(7, "pass", checks),),
        changes={"confirmed": [(date(2026, 12, 1), "정상 → 주의")]},
    )
    item = next(i for i in brief_answers(brief, context=ctx) if i.insight == "confirmed")
    assert item.status["accuracy"]["text"] == "수집 실행 #7 검사 2/2 통과"
    assert "2026-12-01 정상 → 주의" in item.status["comparability"]["text"]
    missing = next(
        i
        for i in brief_answers(brief, context=_ctx(date(2026, 11, 27)))
        if i.insight == "confirmed"
    )
    assert missing.status["accuracy"]["text"] == "수집 실행 #7 검사 기록 없음"


def test_load_context(session_factory):
    with session_factory() as session:
        run = RecordRun(
            job="chamgagyeok-prices", started_at=datetime(2026, 11, 21, tzinfo=UTC),
            status="done", trigger="schedule", record_count=4, verdict="pass",
            checks=[{"name": "count", "passed": True, "message": "4건"}],
        )  # fmt: skip
        session.add(run)
        session.flush()
        observations.write_rows(session, _rows(), run.id, "run")
        session.commit()
        brief = build_brief(observations.recent_rows(session), CHAINS)
        ctx = load_context(session, brief, today=date(2026, 11, 27))
    assert ctx.survey_dates == (date(2026, 11, 6), date(2026, 11, 20))
    assert [(r.run_id, r.verdict, r.passed) for r in ctx.runs] == [(run.id, "pass", 1)]
    assert ctx.changes == {}
