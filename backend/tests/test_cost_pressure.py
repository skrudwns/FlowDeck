from datetime import date

from test_brief import CHAINS, NOW, PREV, rows_for, sample
from test_cli_brief import store

from flowdeck import cli
from flowdeck.brief import cost_pressure, dashboard, subscriptions
from flowdeck.brief.answers import brief_answers
from flowdeck.brief.cards import build_brief
from flowdeck.brief.catalog import CATALOG
from flowdeck.brief.subscriptions import Subscription
from flowdeck.models import CostSeries
from flowdeck.trust.card import FORBIDDEN

WHEAT = "401Y015:101112AA/W"


def months(start: str, values: list[float]) -> dict[int, float]:
    y, m = map(int, start.split("-"))
    first = y * 12 + m - 1
    return {first + i: v for i, v in enumerate(values)}


def flat_then(jumps: dict[str, float], last: str = "2026-11") -> dict[int, float]:
    """2010-01부터 last까지 100. jumps의 달부터 그 배수로 뛴다."""
    y, m = map(int, last.split("-"))
    n = (y * 12 + m - 1) - (2010 * 12) + 1
    out = months("2010-01", [100.0] * n)
    for at, factor in jumps.items():
        ay, am = map(int, at.split("-"))
        for k in out:
            if k >= ay * 12 + am - 1:
                out[k] *= factor
    return out


def test_event_rule_matches_an0013():
    # 6개월 새 20%면 사건 시작. 뒤 12개월 안의 두 번째 급등은 새 사건이 아니다
    a = cost_pressure.assess(flat_then({"2012-03": 1.2, "2012-10": 1.2}))
    assert a["events"] == 1
    # 13개월 뒤면 새 사건
    a = cost_pressure.assess(flat_then({"2012-03": 1.2, "2013-04": 1.2}))
    assert a["events"] == 2
    # 14%는 기준(15%) 아래
    assert cost_pressure.assess(flat_then({"2012-03": 1.14}))["events"] == 0


def test_signal_is_on_for_twelve_months():
    on = cost_pressure.assess(flat_then({"2026-05": 1.18}))
    assert on["active"] and on["start"] == "2026-05" and on["until"] == "2027-05"
    # 급등이 이미 반영된 뒤라 마지막 달의 6개월 변화는 0이어도 신호는 켜져 있다
    assert round(on["start_change"], 2) == 0.18 and round(on["change"], 2) == 0.0
    # 마지막 자료 달이 사건 시작 12개월 뒤면 꺼진다
    off = cost_pressure.assess(flat_then({"2025-11": 1.18}))
    assert not off["active"] and off["start"] == "2025-11" and off["until"] is None
    assert cost_pressure.assess({}) is None


def test_relevant_by_category():
    costs = cost_pressure.signals({WHEAT: flat_then({}), "401Y015:301141AA/W": flat_then({})})
    assert [c["name"] for c in costs] == ["맥류및잡곡", "원당"]
    picked = cost_pressure.relevant(costs, {"컵라면", "생수"}, everything=False)
    assert [(c["name"], c["matched"]) for c in picked] == [("맥류및잡곡", ["컵라면"])]
    assert cost_pressure.relevant(costs, {"생수"}, everything=False) == []
    assert len(cost_pressure.relevant(costs, set(), everything=True)) == 2


def _picked(sub):
    rows = sample() + rows_for("1", NOW, {"D": 950}) + rows_for("1", PREV, {"D": 800})
    brief = build_brief(rows, CHAINS)
    return brief, subscriptions.select(brief_answers(brief), sub)


def test_brief_shows_cost_pressure_when_on():
    sub = Subscription("s", "라면 가게", ("watch",), goods=("1",))  # 표본의 분류는 라면
    brief, picked = _picked(sub)
    costs = subscriptions.costs_for(
        brief, sub, cost_pressure.signals({WHEAT: flat_then({"2026-05": 1.18})})
    )
    v = subscriptions.view(sub, picked, brief.date, costs=costs)
    assert [c["name"] for c in v["costs"]] == ["맥류및잡곡"]
    assert v["costs"][0]["chance"]["text"] == "10번 중 8~9번"
    assert any(p["name"] == CATALOG["cost_pressure"].name for p in v["predictions"])
    assert CATALOG["cost_change"].name in v["observations"]
    line = subscriptions.cost_headline(v["costs"])
    assert line.startswith("원가 압력: 맥류및잡곡(밀·옥수수) 수입물가가 2026-05까지 6개월 새 +18%")
    assert "10번 중 8~9번(2027-05까지 본다)" in line
    text = subscriptions.render(sub, picked, brief.date, costs=costs)
    assert "### 원가 압력 (수입물가 → 소비자물가 품목)" in text
    assert (
        "| 맥류및잡곡(밀·옥수수) | +0.0% (2026-11) | 켜짐 (2026-05에 6개월 +18.0%, 2027-05까지) |"
        in text
    )
    assert "12개월 안에 짝지은 품목의 물가가 전체 물가보다 3% 넘게 더 오른 비율이 86.0%" in text
    assert "원가 출처: 한국은행 경제통계시스템(ECOS)" in text
    html = dashboard.render_html(v)
    assert "<h2>원가 압력</h2>" in html and 'class="signal-on"' in html
    assert not any(word in html + text for word in FORBIDDEN)


def test_brief_says_below_threshold_when_off():
    sub = Subscription("s", "라면 가게", ("watch",), goods=("1",))
    brief, picked = _picked(sub)
    costs = subscriptions.costs_for(
        brief, sub, cost_pressure.signals({WHEAT: flat_then({"2026-09": 1.05})})
    )
    v = subscriptions.view(sub, picked, brief.date, costs=costs)
    assert v["costs"] and not v["costs"][0]["active"]
    assert v["costs"][0]["chance"]["text"] is None
    assert all(p["name"] != CATALOG["cost_pressure"].name for p in v["predictions"])
    assert subscriptions.cost_headline(v["costs"]) == (
        "구독 상품의 원료 수입물가 6개월 변화(2026-11 기준: 맥류및잡곡 +5%)는"
        " 원가 압력 기준 15%보다 작다."
    )
    # 가격 변동 감시를 보지 않으면 원가 압력도 없다
    sourcing = Subscription("s", "가게", ("sourcing",), goods=("1",))
    assert subscriptions.costs_for(brief, sourcing, costs) == []
    # 범위 상품의 분류가 짝지은 품목에 들지 않으면 보이지 않는다
    other = Subscription("s", "가게", ("watch",), categories=("생수",))
    assert subscriptions.costs_for(brief, other, costs) == []


def test_load_and_cli(session_factory, tmp_path):
    store(session_factory)
    with session_factory() as session:
        for i, value in flat_then({"2026-05": 1.2}).items():
            session.add(
                CostSeries(
                    source="ecos",
                    series=WHEAT,
                    period=date(i // 12, i % 12 + 1, 1),
                    name="수입물가지수 / 맥류및잡곡",
                    unit="2020=100",
                    value=value,
                    origin="test",
                )  # fmt: skip
            )
        session.commit()
        loaded = cost_pressure.load(session)
    assert set(loaded) == {WHEAT} and len(loaded[WHEAT]) == 203
    subs = tmp_path / "subs"
    subs.mkdir()
    # 범위를 비운 설정(모든 상품)은 원가 압력 품목을 모두 본다. 오른 가격이 없어도 보인다
    (subs / "ramen.toml").write_text('name = "전체 감시"\npurposes = ["watch"]', encoding="utf-8")
    out = tmp_path / "out"
    code = cli._brief(
        session_factory,
        tmp_path / "b.md",
        None,
        [],
        [],
        subscriptions_dir=subs,
        subscription_out=out,
    )
    assert code == 0
    text = (out / "ramen.md").read_text(encoding="utf-8")
    assert "켜짐 (2026-05에 6개월 +20.0%, 2027-05까지)" in text
