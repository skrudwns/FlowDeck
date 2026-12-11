import subprocess
from pathlib import Path

import pytest

from flowdeck.brief.catalog import CATALOG
from flowdeck.trust.card import FORBIDDEN, card_rows, per_ten, render_card
from flowdeck.trust.check import check, parse_range
from flowdeck.trust.ledger import (
    SIGNAL_COLUMNS,
    LedgerError,
    benjamini_hochberg,
    find_root,
    load_ledger,
    parse_ledger_section,
    render,
)

HEADER = "| " + " | ".join(SIGNAL_COLUMNS) + " |\n|" + "---|" * len(SIGNAL_COLUMNS)
TABLE = (
    "## 대장\n\n"
    + HEADER
    + """
| S1 | 시험 | {grade} | 60.0% | 55.0~65.0% | 50% | 40.0% | +10~+30%p | 0.0100 | 100 | 12 | 조사일 |
{extra}"""
)

RULES = "# AN-0099: 시험\n\n- 상태: 규칙\n\n## 규칙\n\n- 50% 기준\n\n## 결과\n\n<아직>\n"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    (tmp_path / "docs/analysis").mkdir(parents=True)
    return tmp_path


def _commit(repo: Path, text: str, message: str) -> str:
    path = repo / "docs/analysis/0099-test.md"
    path.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _results(text: str, grade: str = "근거 약함", extra: str = "") -> str:
    text = text.replace("<아직>", "60.0%가 맞았다").replace("- 상태: 규칙", "- 상태: 결론")
    return text + "\n" + TABLE.format(grade=grade, extra=extra)


def test_preregistered(repo):
    _commit(repo, RULES, "rules")
    _commit(repo, _results(RULES), "results")
    [note] = load_ledger(repo)
    assert note.status == "사전 등록"
    assert note.rules != note.results
    assert [s.id for s in note.signals] == ["AN-0099:S1"]


def test_results_before_commit_and_placeholder(repo):
    _commit(repo, RULES.replace("<아직>", "(실행 뒤 적는다)"), "rules")
    assert load_ledger(repo)[0].status == "결과 전"


def test_same_commit_is_posthoc(repo):
    _commit(repo, _results(RULES), "rules and results")
    assert load_ledger(repo)[0].status == "사후"


def test_rule_change_after_results_needs_ack(repo):
    _commit(repo, RULES, "rules")
    done = _results(RULES)
    _commit(repo, done, "results")
    sha = _commit(repo, done.replace("50% 기준", "40% 기준"), "loosen")
    [note] = load_ledger(repo)
    assert note.status == "규칙 변경 확인 필요"
    assert note.rule_changes[0].sha == sha
    # 이유를 적어 확인하면 사전 등록으로 본다. 대장 절은 결과 뒤라 규칙 영역이 아니다
    acked = done.replace("50% 기준", "40% 기준") + f"\n- 규칙 변경 확인: {sha[:7]} 오타\n"
    (repo / "docs/analysis/0099-test.md").write_text(acked)
    [note] = load_ledger(repo)
    assert note.status == "사전 등록"
    assert note.acknowledged[0].sha == sha


def test_status_line_is_not_a_rule(repo):
    _commit(repo, RULES, "rules")
    done = _results(RULES)
    _commit(repo, done, "results")
    _commit(repo, done.replace("- 상태: 결론", "- 상태: 결론 (#1)"), "status")
    assert load_ledger(repo)[0].status == "사전 등록"


def test_bad_table():
    with pytest.raises(LedgerError, match="모르는 등급"):
        parse_ledger_section("AN-0099", TABLE.format(grade="좋음", extra=""))
    with pytest.raises(LedgerError, match="겹친다"):
        dup = "| S1 | 시험 | 탈락 | - | - | - | - | - | - | - | - | - |\n"
        parse_ledger_section("AN-0099", TABLE.format(grade="탈락", extra=dup))


def test_render_counts(repo):
    _commit(repo, RULES, "rules")
    _commit(repo, _results(RULES, grade="탈락"), "results")
    text = render(load_ledger(repo))
    assert "| AN-0099:S1 | 시험 | 탈락 |" in text
    assert "신호 1개: 검증됨 0, 근거 약함 0, 탈락 1" in text


def test_per_ten():
    assert per_ten(0.831, 0.861) == "10번 중 8~9번"
    assert per_ten(0.75) == "10번 중 8번"
    assert per_ten(0.909, 0.949) == "10번 중 9번"


def test_parse_range():
    assert parse_range("83.1~86.1%") == (0.831, 0.861)
    assert parse_range("-") is None


# ---------- 실제 저장소: CI는 git 이력 전체를 받는다 (ci.yml fetch-depth: 0) ----------


@pytest.fixture(scope="module")
def real():
    root = find_root()
    if _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        pytest.skip("얕은 클론에는 git 이력이 없다")
    return root, load_ledger(root)


def test_catalog_matches_ledger(real):
    root, _ = real
    assert check(root) == []


def test_cards_render_without_forbidden_words(real):
    _, notes = real
    for insight in CATALOG.values():
        text = render_card(insight, notes)
        assert insight.question in text
        assert not [w for w in FORBIDDEN if w in text], insight.key
    confirmed = render_card(CATALOG["confirmed"], notes)
    assert "10번 중 8~9번" in confirmed and "사전 등록" in confirmed
    assert "관측 사실로만" in render_card(CATALOG["lowest_chain"], notes)


def test_grade_reasons(real):
    from flowdeck.trust.card import grade_reason
    from flowdeck.trust.ledger import signals_by_id

    _, notes = real
    by_id = signals_by_id(notes)

    def reason(key):
        return grade_reason(CATALOG[key], by_id[CATALOG[key].signal][0])

    assert reason("confirmed").startswith("검증됨: 구간 하한 83.1% ≥ 기준 70%")
    assert reason("position_shift") == "근거 약함: 구간 하한 61.1%가 기준 70%보다 낮다"
    assert "10개 미만" in reason("rise_kept")
    assert reason("lowest_chain").startswith("단순 규칙(93.2%)보다 낫지 않다")


def test_benjamini_hochberg():
    # m = 4, q = 0.10: 기준 0.025, 0.05, 0.075, 0.10. 0.07 ≤ 0.075라 앞의 셋이 통과
    ps = {"a": 0.001, "b": 0.04, "c": 0.07, "d": 0.5}
    assert benjamini_hochberg(ps) == {"a", "b", "c"}
    # 앞 순위가 기준을 넘어도 뒤 순위가 기준 안이면 그 앞은 모두 통과 (단계 올림)
    assert benjamini_hochberg({"a": 0.03, "b": 0.04}) == {"a", "b"}
    assert benjamini_hochberg({"a": 0.2}) == set()
    assert benjamini_hochberg({}) == set()


def test_render_lists_multiple_testing(repo):
    _commit(repo, RULES, "rules")
    _commit(repo, _results(RULES), "results")
    text = render(load_ledger(repo))
    assert "| 0.0100 | 통과 |" in text
    assert "p값이 있는 신호 1개를 한 묶음으로 Benjamini-Hochberg(q = 0.10)" in text


def test_verified_needs_multiple_testing(real):
    from dataclasses import replace

    root, _ = real
    fake = {
        "x": replace(CATALOG["lowest_chain"], key="x", grade="verified", observation_only=False)
    }
    problems = check(root, fake)
    assert any("다중 검정" in p for p in problems)


def test_sourcing_card_states_scope():
    # 대형 체인 소매가 비교는 매입가를 답하지 않는다고 근거 카드에 적는다 (AN-0014)
    rows = dict(card_rows(CATALOG["confirmed"], load_ledger(find_root()), None, None))
    assert "질문 틀: 대형 체인 소매가 비교" in rows["무엇에 답하나"]
    assert "매입가는 답하지 않는다" in rows["무엇에 답하나"]


def test_card_shows_blind_holdout():
    # 블라인드 시험 결과는 근거 카드의 따로 된 줄에 적는다 (AN-0015)
    notes = load_ledger(find_root())
    rows = dict(card_rows(CATALOG["current"], notes, None, None))
    assert "79.7%" in rows["처음 보는 기간에서는"]
    assert "사후 분석" in rows["처음 보는 기간에서는"]
    rows = dict(card_rows(CATALOG["confirmed"], notes, None, None))
    assert "사후 분석" not in rows["처음 보는 기간에서는"]
    rows = dict(card_rows(CATALOG["rise_kept"], notes, None, None))
    assert "처음 보는 기간에서는" not in rows
