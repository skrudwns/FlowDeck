import math
import random
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from flowdeck.brief import track_record
from flowdeck.brief.answers import brief_answers
from flowdeck.brief.cards import build_brief
from flowdeck.brief.catalog import CATALOG
from flowdeck.brief.render import render_markdown
from flowdeck.brief.track_record import (
    DOWNGRADED,
    NORMAL,
    UNSCORED,
    WATCH,
    DateScore,
    LiveRecord,
    confidence_sequence,
    judge_status,
    lambert_w_minus1,
    mixture_boundary,
    moving_block_bootstrap,
    optimal_rho,
)
from flowdeck.chamgagyeok.records import CHAINS
from flowdeck.models import BriefClaim, InsightChange
from flowdeck.trust.card import render_card
from flowdeck.trust.ledger import find_root, load_ledger

A, B, C = CHAINS[:3]


def test_lambert_w_minus1():
    for x in (-0.3, -0.05, -0.0025 / math.e, -1e-8):
        w = lambert_w_minus1(x)
        assert w <= -1
        assert abs(w * math.exp(w) - x) < 1e-12
    with pytest.raises(ValueError):
        lambert_w_minus1(0.1)


def test_boundary_matches_paper():
    # Howard 외(2021) 3.5절: α = 0.05, l₀ = 1에서 ρ를 m에 맞추면
    # u(m)/√m ≈ 3.0, u(100m)/√(100m) ≈ 3.6
    m = 5.0
    rho = optimal_rho(m)
    assert abs(m / rho - 8.2) < 0.05  # 식 21: m/ρ = -W₋₁(-α²/e) - 1
    assert round(mixture_boundary(m, rho) / math.sqrt(m), 1) == 3.0
    assert round(mixture_boundary(100 * m, rho) / math.sqrt(100 * m), 1) == 3.6
    # ρ = 1, v = 8.2에서 u ≈ 8.69
    assert abs(mixture_boundary(8.2, 1.0) - 8.69) < 0.01
    # 경계는 m에서 가장 좁다: u(v)/√v가 m 앞뒤에서 더 크다
    ratio = [mixture_boundary(v, rho) / math.sqrt(v) for v in (m / 2, m, 2 * m)]
    assert ratio[1] < ratio[0] and ratio[1] < ratio[2]


def test_confidence_sequence_covers_at_every_look():
    # 매번 들여다봐도 참값을 벗어나는 경로가 5%를 넘지 않는다 (조사일 60개, 300번)
    rng = random.Random(1)
    true, misses = 0.7, 0
    for _ in range(300):
        values = []
        for _ in range(60):
            values.append(sum(rng.random() < true for _ in range(20)) / 20)
            lo, hi = confidence_sequence(values)
            if not lo <= true <= hi:
                misses += 1
                break
    assert misses / 300 <= 0.05


def _record(kind, rates):
    start = date(2025, 1, 3)
    days = [
        DateScore(start + timedelta(days=14 * i), round(r * 20), 20) for i, r in enumerate(rates)
    ]
    return LiveRecord(kind, days)


def test_judge_status():
    assert judge_status(LiveRecord("confirmed"))[0] == UNSCORED
    assert judge_status(_record("confirmed", [0.85] * 30))[0] == NORMAL
    # 확인됨: 백테스트 84.7%, 기준선 74.6%
    status, reason = judge_status(_record("confirmed", [0.55] * 40))
    assert status == WATCH and "되짚어 본 적중률 84.7%" in reason
    status, reason = judge_status(_record("confirmed", [0.3] * 20))
    assert status == DOWNGRADED and "기준선 74.6%" in reason
    # 조사일이 적으면 낮아도 울리지 않는다
    assert judge_status(_record("confirmed", [0.3] * 2))[0] == NORMAL


def _paired(kind, card, base, dates=30, n=20):
    start = date(2025, 1, 3)
    days = [
        DateScore(start + timedelta(days=14 * i), round(card * n), n, n, round(card * n),
                  round(base * n))
        for i in range(dates)
    ]  # fmt: skip
    return LiveRecord(kind, days)


def test_paired_with_baseline():
    # 카드 85%, 단순 규칙 75%: 정상이고 차이를 짝으로 잰다
    record = _paired("confirmed", 0.85, 0.75)
    assert judge_status(record)[0] == NORMAL
    assert record.baseline_live == 0.75 and abs(record.paired_diff - 0.10) < 1e-9
    lo, hi = record.paired_sequence
    assert -1 <= lo < 0.10 < hi <= 1
    assert record.paired_interval == (0.10, 0.10)
    # 단순 규칙보다 조금 못하면 이동 블록 구간으로 주의
    status, reason = judge_status(_paired("confirmed", 0.85, 0.95))
    assert status == WATCH and "단순 규칙과 비교한 적중률 차이의 95% 구간 상한" in reason
    # 크게 못하면 신뢰 수열로 강등 (카드 적중률 자체는 고정 기준선 위)
    status, reason = judge_status(_paired("confirmed", 0.80, 0.80 + 0.19, dates=200))
    assert status == WATCH
    status, reason = judge_status(_paired("confirmed", 0.0 + 0.75, 1.0, dates=200))
    assert status == DOWNGRADED and "신뢰 수열 상한" in reason and "짝지은 조사일 200개" in reason
    # 짝이 없는 옛 카드는 차이를 내지 않는다
    assert _record("confirmed", [0.85] * 30).paired_diff is None


def test_moving_block_bootstrap_widens_with_dependence():
    # 이웃 조사일이 닮은 차이: 블록이 길수록 구간이 넓다
    rng = random.Random(3)
    diffs, x = [], 0.0
    for _ in range(40):
        x = 0.8 * x + rng.gauss(0, 0.05)
        diffs.append(x)
    pairs = [(round((0.5 + d) * 100), 50, 100) for d in diffs]
    lo1, hi1 = moving_block_bootstrap(pairs, length=1)
    lo5, hi5 = moving_block_bootstrap(pairs, length=5)
    assert hi5 - lo5 > hi1 - lo1


def test_recent_window_warns():
    # 누적은 정상이어도 최근 6개 조사일이 낮으면 주의
    status, reason = judge_status(_record("confirmed", [0.95] * 40 + [0.70] * 6))
    assert status == WATCH and "최근 6개 조사일" in reason


def _claims(session, kind, days, hits_per_day, n=10):
    for day in days:
        for j in range(n):
            session.add(
                BriefClaim(
                    survey_date=day, good_id=f"g{j}", kind=kind, chains=A,
                    scored_date=day + timedelta(days=14), hit=j < hits_per_day,
                    stated_rate=CATALOG[kind].rate, catalog_version="2026-12-11",
                )
            )  # fmt: skip


def _brief():
    rows = []
    for day in ("2026-11-06", "2026-11-20"):
        rows += [
            {"date": day, "store_id": f"s{k}", "chain": ch, "good_id": "1", "name": "상품1",
             "price": p}
            for k, (ch, p) in enumerate({A: 100, B: 200, C: 300}.items())
        ]  # fmt: skip
    return build_brief(rows, CHAINS)


def test_downgrades_and_restore(session_factory):
    days = [date(2025, 1, 3) + timedelta(days=14 * i) for i in range(20)]
    with session_factory() as session:
        _claims(session, "confirmed", days, 3)  # 30%: 기준선보다 확실히 낮다
        _claims(session, "current", days, 8)  # 80%: 정상
        session.commit()

        live = track_record.live_records(session)
        by = {r.kind: r for r in live}
        assert by["confirmed"].status == DOWNGRADED and by["current"].status == NORMAL
        added = track_record.record_changes(session, live)
        assert [(c.insight, c.old, c.new) for c in added] == [("confirmed", NORMAL, DOWNGRADED)]
        session.commit()
        assert (
            track_record.record_changes(session, track_record.live_records(session)) == []
        )  # 바뀐 것만 남긴다

        # 강등은 성적이 돌아와도 사람이 되돌릴 때까지 유지한다
        later = [days[-1] + timedelta(days=14 * (i + 1)) for i in range(20)]  # 2026-06까지
        _claims(session, "confirmed", later, 10)
        session.commit()
        live = track_record.live_records(session)
        record = next(r for r in live if r.kind == "confirmed")
        assert record.status == DOWNGRADED

        # 브리프, 답 항목, 근거 카드가 적중률을 쓰지 않는다
        brief = _brief()
        text = render_markdown(brief, "x", live=live)
        assert "**강등**: 확인됨 카드" in text
        assert "실제 성적 감시에서 자동 강등했다" in text
        downgrades = {r.kind: track_record.downgrade_text(r) for r in live if r.downgraded}
        items = [i for i in brief_answers(brief, downgrades) if i.insight == "confirmed"]
        assert items and all(i.kind == "관측" and i.grade is None for i in items)
        assert "84.7%" not in items[0].to_dict()["evidence"]
        history = track_record.changes(session, "confirmed")
        card = render_card(CATALOG["confirmed"], load_ledger(find_root()), record, history)
        assert "감시: 강등" in card and "| 바뀐 기록 |" in card and "정상 → 강등" in card

        # 사람이 되돌리면 그 뒤 조사일만 본다
        with pytest.raises(ValueError):
            track_record.restore(session, "current", "이유")
        with pytest.raises(ValueError):
            track_record.restore(session, "confirmed", " ")
        track_record.restore(
            session, "confirmed", "규칙을 다시 재고 확인했다", "docs/analysis/x.md"
        )
        session.commit()
        record = next(r for r in track_record.live_records(session) if r.kind == "confirmed")
        assert record.status == UNSCORED and record.since is not None
        rows = session.scalars(select(InsightChange).order_by(InsightChange.id)).all()
        assert [(r.old, r.new) for r in rows] == [(NORMAL, DOWNGRADED), (DOWNGRADED, NORMAL)]
        assert rows[-1].reason == "사람 확인: 규칙을 다시 재고 확인했다"
        assert rows[-1].link == "docs/analysis/x.md" and rows[0].link is None


def test_watch_clears_automatically(session_factory):
    days = [date(2025, 1, 3) + timedelta(days=14 * i) for i in range(40)]
    with session_factory() as session:
        _claims(session, "confirmed", days, 6)  # 60%: 백테스트보다 낮고 기준선 근처
        session.commit()
        live = track_record.live_records(session)
        assert next(r for r in live if r.kind == "confirmed").status == WATCH
        track_record.record_changes(session, live)
        session.commit()
        later = [days[-1] + timedelta(days=14 * (i + 1)) for i in range(200)]
        _claims(session, "confirmed", later, 9)
        session.commit()
        live = track_record.live_records(session)
        assert next(r for r in live if r.kind == "confirmed").status == NORMAL
        added = track_record.record_changes(session, live)
        assert [(c.old, c.new) for c in added] == [(WATCH, NORMAL)]
