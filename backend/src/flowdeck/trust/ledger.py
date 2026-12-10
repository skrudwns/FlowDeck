"""사전 등록 대장: 분석 노트와 git 이력에서 만든다 (ADR-0025 3절).

- 규칙 커밋: 노트를 처음 올린 커밋.
- 결과 커밋: "## 결과" 절이 처음 채워진 커밋("<아직>", "(실행 뒤 적는다)" 같은 자리 표시만 있으면
  빈 것으로 본다).
- 규칙 영역: 노트에서 "## 결과" 앞부분. 머리의 "- 상태:", "- 코드:" 줄은 빼고 비교한다.
- 결과 커밋부터 규칙 영역이 바뀐 커밋은 "규칙 변경"이다. 노트의 "## 대장" 절에
  "- 규칙 변경 확인: <커밋> <이유>"로 적은 것은 확인된 것으로 본다.

상태:
- 사전 등록: 규칙 커밋이 결과 커밋보다 앞서고, 확인 안 된 규칙 변경이 없다.
- 결과 전: 결과 절이 아직 비어 있다.
- 사후: 규칙과 결과가 같은 커밋에 처음 올라왔다.
- 규칙 변경 확인 필요: 결과 커밋부터 규칙 영역이 바뀌었는데 확인 줄이 없다.

신호 표는 노트의 "## 대장" 절에 둔다. 결과 절 뒤라 규칙 영역을 바꾸지 않는다.
"""

import json
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

NOTES_DIR = Path("docs/analysis")
LEDGER_PATH = NOTES_DIR / "LEDGER.md"
# 같은 대장을 git 없이 읽는 곳(API)을 위한 구조화된 사본
LEDGER_JSON_PATH = NOTES_DIR / "ledger.json"
NOTE_NAME = re.compile(r"^(\d{4})-.+\.md$")
GRADES = ("검증됨", "근거 약함", "탈락", "통과", "기술 통계")
SIGNAL_COLUMNS = (
    "신호", "이름", "등급", "맞은 비율", "구간", "기준", "기준선", "차이 구간", "p값",
    "판정 수", "단위 수", "단위",
)  # fmt: skip
_META = ("- 상태:", "- 코드:")
_ACK = re.compile(r"^- 규칙 변경 확인:\s*([0-9a-f]{7,40})\s+(.+)$")
_MARK = re.compile(r"^- 표시:\s*(.+)$")
# 결과 절의 자리 표시: "<아직>", "(실행 뒤 적는다)"
_PLACEHOLDER = re.compile(r"^(<[^>]*>|\([^)]*\))$")


class LedgerError(Exception):
    """노트의 대장 절을 읽을 수 없다."""


@dataclass(frozen=True)
class Commit:
    sha: str
    day: date

    @property
    def short(self) -> str:
        return self.sha[:7]


@dataclass(frozen=True)
class Signal:
    analysis: str
    code: str
    name: str
    grade: str
    rate: str
    interval: str
    threshold: str
    baseline: str
    diff: str
    p: str
    judged: str
    units: str
    unit: str

    @property
    def id(self) -> str:
        return f"{self.analysis}:{self.code}"

    @property
    def p_value(self) -> float | None:
        try:
            return float(self.p)
        except ValueError:
            return None


@dataclass(frozen=True)
class Note:
    analysis: str
    title: str
    path: str
    signals: tuple[Signal, ...] = ()
    marks: tuple[str, ...] = ()
    rules: Commit | None = None
    results: Commit | None = None
    rule_changes: tuple[Commit, ...] = ()
    acknowledged: tuple[Commit, ...] = ()
    has_table: bool = False
    status: str = field(default="")


# ---------- 노트 읽기 ----------


def _sections(text: str) -> list[tuple[str, list[str]]]:
    """("머리", 줄들), ("결과", 줄들) ... 처럼 "## " 제목으로 나눈다."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines():
        if line.startswith("## "):
            out.append((line[3:].strip(), []))
        else:
            out[-1][1].append(line)
    return out


def rules_area(text: str) -> list[str]:
    """규칙 영역: "## 결과" 앞부분의 내용 줄. 빈 줄과 머리의 상태·코드 줄은 뺀다."""
    lines = []
    for line in text.splitlines():
        if line.startswith("## 결과"):
            break
        line = line.rstrip()
        if line and not line.startswith(_META):
            lines.append(line)
    return lines


def has_results(text: str) -> bool:
    for heading, lines in _sections(text):
        if heading.startswith("결과"):
            body = [ln.strip() for ln in lines if ln.strip()]
            return any(not _PLACEHOLDER.match(ln) for ln in body)
    return False


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_ledger_section(
    analysis: str, text: str
) -> tuple[tuple[Signal, ...], tuple[str, ...], dict[str, str], bool]:
    """노트의 "## 대장" 절: 신호 표, 표시 줄, 규칙 변경 확인 줄."""
    section = next((lines for heading, lines in _sections(text) if heading == "대장"), None)
    if section is None:
        return (), (), {}, False
    rows = [ln for ln in section if ln.strip().startswith("|")]
    if not rows:
        raise LedgerError(f"{analysis}: 대장 절에 신호 표가 없다")
    header = tuple(_cells(rows[0]))
    if header != SIGNAL_COLUMNS:
        raise LedgerError(f"{analysis}: 신호 표 열이 다르다: {header}")
    signals = []
    for row in rows[2:]:
        cells = _cells(row)
        if len(cells) != len(SIGNAL_COLUMNS):
            raise LedgerError(f"{analysis}: 열 수가 다른 줄: {row}")
        if cells[2] not in GRADES:
            raise LedgerError(f"{analysis}: 모르는 등급 {cells[2]!r} (쓸 수 있는 것: {GRADES})")
        signals.append(Signal(analysis, *cells))
    codes = [s.code for s in signals]
    if len(set(codes)) != len(codes):
        raise LedgerError(f"{analysis}: 신호 이름이 겹친다")
    marks = tuple(m.group(1).strip() for ln in section if (m := _MARK.match(ln.strip())))
    acks = {m.group(1): m.group(2).strip() for ln in section if (m := _ACK.match(ln.strip()))}
    return tuple(signals), marks, acks, True


# ---------- git 이력 ----------


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def find_root(start: Path | None = None) -> Path:
    here = start or Path(__file__).resolve().parent
    return Path(_git(here, "rev-parse", "--show-toplevel").strip())


def history(root: Path, path: str) -> list[tuple[Commit, str]]:
    """노트를 바꾼 커밋과 그때의 내용, 오래된 것부터. 이름이 바뀐 것도 따라간다."""
    out = _git(root, "log", "--follow", "--format=%x00%H %cs", "--name-only", "--", path)
    entries = []
    for chunk in out.split("\x00")[1:]:
        lines = [ln for ln in chunk.splitlines() if ln.strip()]
        sha, day = lines[0].split()
        at_path = lines[1] if len(lines) > 1 else path
        entries.append(
            (Commit(sha, date.fromisoformat(day)), _git(root, "show", f"{sha}:{at_path}"))
        )
    entries.reverse()
    return entries


def judge_history(entries: list[tuple[Commit, str]], acks: dict[str, str]) -> dict:
    """규칙 커밋, 결과 커밋, 규칙 변경, 상태."""
    if not entries:
        return {"rules": None, "results": None, "rule_changes": (), "acknowledged": (),
                "status": "커밋 전"}  # fmt: skip
    rules = entries[0][0]
    results_at = next((i for i, (_, text) in enumerate(entries) if has_results(text)), None)
    if results_at is None:
        return {"rules": rules, "results": None, "rule_changes": (), "acknowledged": (),
                "status": "결과 전"}  # fmt: skip
    results = entries[results_at][0]
    if results_at == 0:
        return {"rules": rules, "results": results, "rule_changes": (), "acknowledged": (),
                "status": "사후"}  # fmt: skip
    changed = []
    for i in range(results_at, len(entries)):
        if rules_area(entries[i][1]) != rules_area(entries[i - 1][1]):
            changed.append(entries[i][0])
    acked = tuple(c for c in changed if any(c.sha.startswith(a) for a in acks))
    open_ = tuple(c for c in changed if c not in acked)
    return {
        "rules": rules,
        "results": results,
        "rule_changes": open_,
        "acknowledged": acked,
        "status": "규칙 변경 확인 필요" if open_ else "사전 등록",
    }


# ---------- 대장 ----------


def note_paths(root: Path) -> list[Path]:
    return sorted(p for p in (root / NOTES_DIR).glob("*.md") if NOTE_NAME.match(p.name))


def load_note(root: Path, path: Path) -> Note:
    text = path.read_text()
    analysis = f"AN-{NOTE_NAME.match(path.name).group(1)}"
    first = text.splitlines()[0] if text else ""
    title = first.split(":", 1)[1].strip() if ":" in first else first.lstrip("# ").strip()
    signals, marks, acks, has_table = parse_ledger_section(analysis, text)
    rel = str(path.relative_to(root))
    judged = judge_history(history(root, rel), acks)
    return Note(analysis, title, rel, signals, marks, has_table=has_table, **judged)


def load_ledger(root: Path) -> list[Note]:
    return [load_note(root, p) for p in note_paths(root)]


def _commit_dict(c: Commit | None) -> dict | None:
    return {"sha": c.sha, "day": c.day.isoformat()} if c else None


def _commit_from(d: dict | None) -> Commit | None:
    return Commit(d["sha"], date.fromisoformat(d["day"])) if d else None


def to_json(notes: list[Note]) -> str:
    """대장을 JSON으로. `flowdeck trust ledger --write`가 LEDGER.md와 같이 쓴다."""
    data = [
        {
            "analysis": n.analysis, "title": n.title, "path": n.path, "status": n.status,
            "has_table": n.has_table, "marks": list(n.marks),
            "rules": _commit_dict(n.rules), "results": _commit_dict(n.results),
            "rule_changes": [_commit_dict(c) for c in n.rule_changes],
            "acknowledged": [_commit_dict(c) for c in n.acknowledged],
            "signals": [
                {f: getattr(s, f) for f in Signal.__dataclass_fields__} for s in n.signals
            ],
        }
        for n in notes
    ]  # fmt: skip
    return json.dumps({"notes": data}, ensure_ascii=False, indent=1) + "\n"


def from_json(text: str) -> list[Note]:
    notes = []
    for d in json.loads(text)["notes"]:
        notes.append(
            Note(
                analysis=d["analysis"], title=d["title"], path=d["path"],
                signals=tuple(Signal(**s) for s in d["signals"]), marks=tuple(d["marks"]),
                rules=_commit_from(d["rules"]), results=_commit_from(d["results"]),
                rule_changes=tuple(_commit_from(c) for c in d["rule_changes"]),
                acknowledged=tuple(_commit_from(c) for c in d["acknowledged"]),
                has_table=d["has_table"], status=d["status"],
            )
        )  # fmt: skip
    return notes


def package_root() -> Path:
    """이 패키지가 든 저장소의 맨 위 (backend/src/flowdeck/trust/ledger.py에서 네 칸 위)."""
    return Path(__file__).resolve().parents[4]


def read_ledger_json(root: Path | None = None) -> list[Note]:
    """git 없이 대장을 읽는다 (API)."""
    return from_json(((root or package_root()) / LEDGER_JSON_PATH).read_text())


def signals_by_id(notes: list[Note]) -> dict[str, tuple[Signal, Note]]:
    return {s.id: (s, n) for n in notes for s in n.signals}


def totals(notes: list[Note]) -> dict[str, int]:
    counts = {g: 0 for g in GRADES}
    for n in notes:
        for s in n.signals:
            counts[s.grade] += 1
    return counts


# 다중 검정: 대장 전체(누적)를 한 묶음으로 Benjamini-Hochberg (ADR-0025 4절)
FDR_Q = 0.10


def benjamini_hochberg(p_values: dict[str, float], q: float = FDR_Q) -> set[str]:
    """p값이 있는 신호 중 FDR q에서 통과하는 것. p(i) ≤ q·i/m인 가장 큰 i까지 모두 통과."""
    ordered = sorted(p_values.items(), key=lambda kv: (kv[1], kv[0]))
    m = len(ordered)
    cut = 0
    for i, (_, p) in enumerate(ordered, start=1):
        if p <= q * i / m:
            cut = i
    return {key for key, _ in ordered[:cut]}


def fdr(notes: list[Note]) -> tuple[dict[str, float], set[str]]:
    """묶음(p값이 있는 신호)과 통과한 신호."""
    family = {s.id: s.p_value for n in notes for s in n.signals if s.p_value is not None}
    return family, benjamini_hochberg(family)


def _commit(c: Commit | None) -> str:
    return f"{c.short} ({c.day})" if c else "-"


def render(notes: list[Note]) -> str:
    lines = [
        "# 사전 등록 대장",
        "",
        "`flowdeck trust ledger --write`로 만든다. 손으로 고치지 않는다 (ADR-0025).",
        "",
        "- 규칙 커밋: 노트를 처음 올린 커밋. 결과 커밋: 결과 절이 처음 채워진 커밋.",
        "- 사전 등록: 규칙 커밋이 결과 커밋보다 앞서고, 그 뒤 규칙을 바꾸지 않았다"
        "(바꿨다면 이유를 노트에 적고 확인했다).",
        "- 사후: 규칙과 결과가 같은 커밋에 처음 올라왔다. 결과를 보고 규칙을 정했을 수 있다.",
        "- 커밋은 `git show <커밋>`으로 누구나 확인할 수 있다.",
        "",
        "## 분석",
        "",
        "| 분석 | 제목 | 규칙 커밋 | 결과 커밋 | 상태 | 확인한 규칙 변경 | 표시 |",
        "|---|---|---|---|---|---|---|",
    ]
    for n in notes:
        name = Path(n.path).name
        acked = ", ".join(c.short for c in n.acknowledged) or "-"
        if n.rule_changes:
            acked += " / 확인 안 됨: " + ", ".join(c.short for c in n.rule_changes)
        marks = "; ".join(n.marks) or "-"
        lines.append(
            f"| [{n.analysis}]({name}) | {n.title} | {_commit(n.rules)} | {_commit(n.results)} "
            f"| {n.status} | {acked} | {marks} |"
        )
    lines += [
        "",
        "## 신호",
        "",
        "등급을 낸 모든 신호다. 떨어진 것도 지우지 않는다."
        " 대장 절이 없는 노트(AN-0007 이전 탐색 등)는 신호를 세지 않았다.",
        "",
        "| 신호 | 이름 | 등급 | 맞은 비율 | 구간 | 기준 | 기준선 | 차이 구간 | p값 | 다중 검정 "
        "| 판정 수 | 단위 수 | 분석 상태 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    family, passed = fdr(notes)
    for n in notes:
        for s in n.signals:
            units = f"{s.units} {s.unit}".strip()
            mt = "-" if s.id not in family else ("통과" if s.id in passed else "못 넘음")
            lines.append(
                f"| {s.id} | {s.name} | {s.grade} | {s.rate} | {s.interval} | {s.threshold} "
                f"| {s.baseline} | {s.diff} | {s.p} | {mt} | {s.judged} | {units} | {n.status} |"
            )
    t = totals(notes)
    summary = ", ".join(f"{g} {t[g]}" for g in GRADES)
    lines += [
        "",
        "## 다중 검정",
        "",
        f"p값이 있는 신호 {len(family)}개를 한 묶음으로 Benjamini-Hochberg(q = {FDR_Q:.2f})를 "
        f"적용했다. 통과 {len(passed)}개. 묶음은 누적이라 신호를 더 시험하면 다시 계산한다.",
        "",
        "- p값: 기준선과의 차이가 0 이하인 부트스트랩 재표본 비율(한쪽).",
        "- 통과: 기준선보다 낫다는 것이 여러 신호를 시험한 것을 감안해도 남는다."
        " 등급의 다른 조건(구간 하한 ≥ 기준 등)과 함께 봐야 한다.",
        "- 기준선이 없던 옛 분석(AN-0008·0009)과 조사일이 하나뿐인 신호는"
        " p값이 없어 묶음에 넣지 않았다."
        " AN-0008·0009의 카드는 AN-0010에서 기준선과 함께 다시 시험했다.",
        "",
        "## 합계",
        "",
        f"신호 {sum(t.values())}개: {summary}.",
        "",
    ]
    return "\n".join(lines)
