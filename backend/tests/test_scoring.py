from datetime import date

from sqlalchemy import select

from flowdeck.brief import scoring, track_record
from flowdeck.brief.cards import build_brief
from flowdeck.brief.catalog import CATALOG_VERSION
from flowdeck.brief.render import render_markdown
from flowdeck.brief.scoring import judge
from flowdeck.brief.track_record import LiveRecord
from flowdeck.chamgagyeok import observations
from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.models import BriefClaim

# 체인 앞 셋을 A, B, C로 쓴다. 점포 ID는 체인마다 하나
A, B, C = CHAINS[:3]
STORE = {A: "s1", B: "s2", C: "s3"}


def obs(day, good, prices):
    return [
        {"date": day, "store_id": STORE[ch], "chain": ch, "good_id": good, "name": f"상품{good}",
         "price": p}
        for ch, p in prices.items()
    ]  # fmt: skip


def test_judge():
    assert judge([A], {A: 100, B: 200, C: 300}) is True
    assert judge([A, B], {A: 200, B: 100, C: 300}) is True
    assert judge([A], {A: 200, B: 100, C: 300}) is False
    assert judge([A], {A: 100, B: 100, C: 300}) is True  # 공동 1위
    assert judge([A], {B: 100, C: 300}) is None  # 체인이 둘뿐
    assert judge([A], {B: 100, C: 300, CHAINS[3]: 50}) is None  # 이름 붙인 체인 가격 없음


def test_record_score_and_live_rates(session_factory):
    rows = (
        obs("2026-11-06", "1", {A: 900, B: 1000, C: 1100})
        + obs("2026-11-20", "1", {A: 900, B: 1000, C: 1100})  # 1: A 확인됨
        + obs("2026-11-06", "2", {A: 500, B: 400, C: 600})
        + obs("2026-11-20", "2", {A: 500, B: 450, C: 300})  # 2: C 이번 조사
        + obs("2026-11-20", "3", {A: 100, B: 200, C: 300})  # 3: A 이번 조사
    )
    with session_factory() as session:
        observations.write_rows(session, rows, None, "backfill")
        brief = build_brief(observations.recent_rows(session), CHAINS)
        assert scoring.record_claims(session, brief) == 4  # 1 확인됨·이번, 2 이번, 3 이번
        assert scoring.record_claims(session, brief) == 0  # 다시 만들어도 한 번
        session.commit()
        # 다음 조사일이 아직 없으면 채점하지 않는다
        assert scoring.score_claims(session, CHAINS) == 0

        later = (
            obs("2026-12-04", "1", {A: 950, B: 1000, C: 1100})  # A 그대로 → 맞음
            + obs("2026-12-04", "2", {A: 500, B: 400, C: 450})  # C 아님 → 틀림
            + obs("2026-12-04", "3", {A: 100, B: 200})  # 체인 둘뿐 → 판정 못 함
        )
        observations.write_rows(session, later, None, "run")
        assert scoring.score_claims(session, CHAINS) == 4
        session.commit()
        claims = {
            (c.good_id, c.kind): (c.scored_date, c.hit) for c in session.scalars(select(BriefClaim))
        }
        dec4 = date(2026, 12, 4)
        assert claims == {
            ("1", "confirmed"): (dec4, True),
            ("1", "current"): (dec4, True),
            ("2", "current"): (dec4, False),
            ("3", "current"): (dec4, None),
        }
        assert scoring.score_claims(session, CHAINS) == 0  # 한 번만 채점

        rates = {r.kind: r for r in track_record.live_records(session)}
        assert (rates["confirmed"].briefs, rates["confirmed"].judged, rates["confirmed"].hits) == (
            1,
            1,
            1,
        )
        assert (rates["current"].judged, rates["current"].hits) == (2, 1)
        # 내보낼 때 말한 적중률과 카드 목록 판을 남겼다
        stated = {
            (c.kind, c.stated_rate, c.catalog_version) for c in session.scalars(select(BriefClaim))
        }
        assert stated == {
            ("confirmed", 0.847, CATALOG_VERSION),
            ("current", 0.754, CATALOG_VERSION),
        }
        assert abs(rates["confirmed"].brier - (1 - 0.847) ** 2) < 1e-9
        assert abs(rates["confirmed"].brier_baseline - (1 - 0.746) ** 2) < 1e-9

        text = render_markdown(brief, "x", live=list(rates.values()))
        assert "## 지난 브리프는 맞았나" in text
        assert (
            "| 확인됨 | 1회 | 1/1 | 조사일별 100% (조사일 10개 전이라 아직 판단 이름) | 84.7% "
            "| 정상 (신뢰 수열 0%~100%) |"
        ) in text
        assert (
            "| 이번 조사 | 1회 | 1/2 | 조사일별 50% (조사일 10개 전이라 아직 판단 이름) | 75.4% |"
            in text
        )
        assert "Brier 점수(낮을수록 좋음): 확인됨 0.023" in text
        assert "**주의**" not in text and "**강등**" not in text  # 조사일 하나로는 울리지 않는다


def test_live_section_before_any_score():
    empty = [LiveRecord("confirmed"), LiveRecord("current")]
    brief = build_brief(
        obs("2026-11-06", "1", {A: 1, B: 2, C: 3}) + obs("2026-11-20", "1", {A: 1, B: 2, C: 3}),
        CHAINS,
    )
    assert "아직 채점한 브리프가 없다" in render_markdown(brief, "x", live=empty)
    assert "지난 브리프는 맞았나" not in render_markdown(brief, "x")


def test_baseline_chains_are_scored_with_the_card(session_factory):
    rows = (
        obs("2026-10-23", "1", {A: 1000, B: 900, C: 1100})
        + obs("2026-11-06", "1", {A: 1000, B: 900, C: 1100})
        + obs("2026-11-20", "1", {A: 800, B: 900, C: 1100})  # 이번 조사 A, 지금까지 가장 자주 B
    )
    with session_factory() as session:
        observations.write_rows(session, rows, None, "backfill")
        assert scoring.habit_chains(session, date(2026, 11, 20), {"1"}, CHAINS) == {"1": [B]}
        brief = build_brief(observations.recent_rows(session), CHAINS)
        scoring.record_claims(session, brief, chains=CHAINS)
        session.commit()
        claim = session.scalars(select(BriefClaim)).one()
        assert (claim.chains, claim.baseline_chains) == (A, B)

        observations.write_rows(
            session, obs("2026-12-04", "1", {A: 800, B: 900, C: 1100}), None, "run"
        )
        scoring.score_claims(session, CHAINS)
        session.commit()
        assert (claim.hit, claim.baseline_hit) == (True, False)
        record = {r.kind: r for r in track_record.live_records(session)}["current"]
        assert (record.paired, record.baseline_live, record.paired_diff) == (1, 0.0, 1.0)
