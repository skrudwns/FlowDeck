from pathlib import Path

import pytest
from test_brief import CHAINS, NOW, PREV, rows_for, sample
from test_cli_brief import store

from flowdeck import cli
from flowdeck.brief import subscriptions
from flowdeck.brief.answers import brief_answers
from flowdeck.brief.cards import build_brief
from flowdeck.brief.subscriptions import Subscription, SubscriptionError

EXAMPLES = Path(__file__).resolve().parents[1] / "subscriptions"


def write(tmp_path, name, text):
    path = tmp_path / f"{name}.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_and_validate(tmp_path):
    sub = subscriptions.load(
        write(tmp_path, "shop", 'name = "가게"\npurposes = ["sourcing"]\ngoods = ["1"]\n')
    )
    assert (sub.key, sub.name, sub.purposes, sub.goods) == ("shop", "가게", ("sourcing",), ("1",))
    bad = {
        "name 없음": 'purposes = ["sourcing"]',
        "모르는 질문 틀": 'name = "x"\npurposes = ["forecast"]',
        "아직 받지 않음": 'name = "x"\npurposes = ["my_price"]',
        "빈 질문 틀": 'name = "x"\npurposes = []',
        "모르는 칸": 'name = "x"\npurposes = ["watch"]\nemail = "a@b"',
        "문자열 아님": 'name = "x"\npurposes = ["watch"]\ngoods = [1]',
    }
    for label, text in bad.items():
        with pytest.raises(SubscriptionError):
            subscriptions.load(write(tmp_path, "bad", text))
        assert label


def test_examples_load():
    subs = subscriptions.load_dir(EXAMPLES)
    assert [s.key for s in subs] == ["example-cafe", "example-snack-shop"]


def test_wants_scope():
    sub = Subscription("s", "s", ("sourcing",), categories=("라면",), keywords=("새우",))
    assert sub.wants({"good_id": "9", "name": "진라면", "category": "라면"})
    assert not sub.wants({"good_id": "9", "name": "육개장", "category": "컵라면"})  # 분류는 정확히
    assert sub.wants({"good_id": "9", "name": "새우깡", "category": "스낵과자"})
    assert Subscription("all", "all", ("watch",)).wants({"good_id": "1"})


def test_select_by_purpose_and_scope():
    items = brief_answers(build_brief(sample(), CHAINS))
    only_one = Subscription("s", "s", ("sourcing",), goods=("1",))
    picked = subscriptions.select(items, only_one)
    assert {i.purpose for i in picked} == {"sourcing"}
    product_goods = {i.target["good_id"] for i in picked if "good_id" in i.target}
    assert product_goods == {"1"}
    # 체인 전체 답(체인 위치, 전체 최저가 체인)은 질문 틀이 맞으면 같이 들어간다
    assert {"chain_position", "lowest_chain"} <= {i.insight for i in picked}
    # 질문 틀이 다르면 빠진다
    watch = subscriptions.select(items, Subscription("w", "w", ("watch",), goods=("1",)))
    assert all(i.purpose == "watch" for i in watch)


def test_render_subscription():
    rows = sample() + rows_for("1", NOW, {"D": 950})
    rows += rows_for("1", PREV, {"D": 800})  # D가 19% 올림
    brief = build_brief(rows, CHAINS)
    sub = Subscription("s", "가게", ("sourcing", "substitute", "watch"), goods=("1", "3"))
    picked = subscriptions.select(brief_answers(brief), sub)
    text = subscriptions.render(
        sub, picked, brief.date, subscriptions.unanswered(brief, sub), "자료 지연: 테스트", "출처"
    )
    assert text.startswith(f"# 가게: {NOW} 조사 맞춤 브리프")
    assert "**자료 지연: 테스트.**" in text
    assert "- 질문 틀: 대형 체인 소매가 비교, 대체 상품, 가격 변동 감시" in text
    assert "- 범위: 상품 번호 2개 → 이번 조사에 답한 상품 1개" in text
    assert "매입가는 답하지 않는다" in text
    assert (
        "| 상품1 | A (이번 조사) | 900원 (세일 표기) | 900원 ~ 1,200원 (4곳) | - | 검증된 예측 |"
        in text
    )
    assert "| 상품1 | D | 800원 | 950원 | +18.8% | 관측 |" in text
    assert "범위 안에 단위가격을 비교할 분류" in text
    # 체인 두 곳뿐인 상품3은 답하지 못한 이유가 나온다
    assert "- **상품3**: 이번 조사에 가격이 있는 체인이 2곳이다" in text
    assert "체인 전체(범위의 상품이 아니라 조사한 모든 상품 기준)" in text
    assert "## 근거" in text and "이번 조사 최저가 체인" in text
    assert "가장 싸거나 같은 값이면 맞음으로 쳤다" in text
    assert text.rstrip().endswith("출처: 출처")


def test_empty_subscription_says_so():
    brief = build_brief(sample(), CHAINS)
    sub = Subscription("s", "가게", ("watch",), goods=("4",))  # 4는 오른 가격이 없다
    text = subscriptions.render(sub, subscriptions.select(brief_answers(brief), sub), brief.date)
    assert "범위 안에서 이전 조사보다 크게 오른 가격이 없다" in text
    assert "범위와 질문 틀에 맞는 답이 이번 조사에는 없다" in text


def test_cli_writes_subscription_briefs(session_factory, tmp_path):
    store(session_factory)
    subs = tmp_path / "subs"
    subs.mkdir()
    write(
        subs, "ramen", 'name = "라면 가게"\npurposes = ["sourcing", "watch"]\nkeywords = ["라면"]'
    )
    out = tmp_path / "out"
    code = cli._brief(
        session_factory, tmp_path / "b.md", None, [], [],
        subscriptions_dir=subs, subscription_out=out,
    )  # fmt: skip
    assert code == 0
    text = (out / "ramen.md").read_text(encoding="utf-8")
    assert text.startswith("# 라면 가게: 2026-12-04 조사 맞춤 브리프")
    assert "| 라면(5입) |" in text
    # 둘 중 하나만 주면 거절
    assert cli._brief(session_factory, tmp_path / "b.md", None, [], [], subscriptions_dir=subs) == 2


def test_store_note_goes_under_table_not_into_evidence():
    rows = rows_for("1", PREV, {"롯데슈퍼": 900, "B": 1000, "C": 1100})
    rows += rows_for("1", NOW, {"롯데슈퍼": 900, "B": 1000, "C": 1100})
    brief = build_brief(rows, ("롯데슈퍼", "B", "C"))
    sub = Subscription("s", "가게", ("sourcing",))
    text = subscriptions.render(sub, subscriptions.select(brief_answers(brief), sub), brief.date)
    table, evidence = text.split("## 근거")
    assert "롯데슈퍼 가격은 점포마다 달라 조사한 점포 기준이다." in table
    assert "조사한 점포 기준" not in evidence
