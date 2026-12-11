"""맞춤 브리프 대시보드: 구독 설정 하나를 HTML 파일 한 장으로 (ADR-0021).

마크다운 맞춤 브리프와 같은 자료 모형(subscriptions.view)을 읽는다. 숫자를 새로 만들지 않고
보여 주기만 한다. 파일 한 장에 스타일까지 들어 있어 그대로 보내거나 올릴 수 있다. 글꼴만
Pretendard를 CDN에서 받고, 못 받으면 시스템 한글 글꼴로 보인다.

디자인 원칙: 증권 리포트처럼 숫자가 주인공이다. 색은 강조 하나(가장 싼 곳, 초록)와 경고
하나(오른 가격, 적갈색)만 쓴다. 카드 그림자, 그라디언트, 이모지는 쓰지 않는다. 반복 요소는
"다음 조사에도 맞을 가능성"을 10칸으로 그린 점 막대 하나다.
"""

from html import escape
from typing import Any

from flowdeck.brief.subscriptions import headline

FONT = (
    "https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/"
    "pretendardvariable-dynamic-subset.min.css"
)

CSS = """
:root {
  --bg: #f7f6f2; --surface: #ffffff; --ink: #16181d; --muted: #585c63; --faint: #8b8f96;
  --rule: #e3e1db; --rule-strong: #c9c6be;
  --accent: #0f5b3e; --accent-soft: #dcebe3; --warn: #9a3412; --warn-soft: #f6e3d8;
  --notice: #7a4f00; --notice-soft: #fbf1dc;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font-family: "Pretendard Variable", Pretendard, -apple-system, "Apple SD Gothic Neo",
    "Malgun Gothic", system-ui, sans-serif;
  font-size: 15px; line-height: 1.6; word-break: keep-all; overflow-wrap: anywhere;
}
.num, td.n, th.n { font-variant-numeric: tabular-nums; }
.page { max-width: 1080px; margin: 0 auto; padding: 40px 24px 64px; }

.masthead { display: flex; justify-content: space-between; align-items: flex-end; gap: 24px;
  padding-bottom: 20px; border-bottom: 2px solid var(--ink); }
.eyebrow { font-size: 12px; font-weight: 600; letter-spacing: 0.04em; color: var(--muted); }
h1 { margin: 4px 0 0; font-size: 28px; line-height: 1.25; letter-spacing: -0.02em; }
.meta { margin: 0; color: var(--muted); font-size: 13px; text-align: right; }
.meta b { color: var(--ink); font-weight: 600; }
.notice { margin: 16px 0 0; padding: 10px 14px; background: var(--notice-soft);
  color: var(--notice); font-size: 14px; }

.lead { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 48px;
  padding: 32px 0;
  border-bottom: 1px solid var(--rule); }
.kicker { margin: 0; font-size: 14px; font-weight: 600; color: var(--muted); }
.answer { margin: 4px 0 8px; font-size: 44px; font-weight: 700; line-height: 1.1;
  letter-spacing: -0.03em; color: var(--accent); }
.lead p.sub { margin: 0; font-size: 15px; color: var(--ink); }
.lead p.sub b { font-weight: 700; }
.lead .fine { margin-top: 12px; font-size: 13px; color: var(--muted); }

.bars { width: 100%; border-collapse: collapse; font-size: 14px; }
.bars caption { text-align: left; font-size: 13px; color: var(--muted); padding-bottom: 8px; }
.bars td { padding: 7px 0; border-bottom: 1px solid var(--rule); vertical-align: middle; }
.bars td.name { width: 96px; font-weight: 600; white-space: nowrap; }
.bars td.bar { padding: 0 12px; }
.bars td.n { width: 72px; text-align: right; white-space: nowrap; }
.bars td.cover { width: 64px; text-align: right; color: var(--muted); white-space: nowrap; }
.bars tr.pick td.name, .bars tr.pick td.n { color: var(--accent); }
.track { position: relative; height: 8px; background: var(--rule); }
.fill { position: absolute; left: 0; top: 0; bottom: 0; background: var(--rule-strong); }
tr.pick .fill { background: var(--accent); }
tr.thin td { color: var(--faint); }

.figures { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
  border-bottom: 1px solid var(--rule); }
.figure { padding: 20px 20px 20px 0; }
.figure + .figure { padding-left: 20px; border-left: 1px solid var(--rule); }
.figure .label { font-size: 13px; color: var(--muted); }
.figure .value { margin-top: 2px; font-size: 26px; font-weight: 700; letter-spacing: -0.02em; }
.figure .value small { font-size: 15px; font-weight: 500; color: var(--muted); }
.figure .note { margin-top: 6px; font-size: 13px; color: var(--muted); }
.figure .meter { flex-wrap: wrap; white-space: normal; gap: 4px 8px; }

section { padding-top: 40px; }
h2 { margin: 0 0 4px; font-size: 19px; letter-spacing: -0.02em; }
.desc { margin: 0 0 16px; color: var(--muted); font-size: 14px; }

.table-wrap { overflow-x: auto; }
table.data { width: 100%; border-collapse: collapse; font-size: 14px; }
table.data th { text-align: left; font-size: 12px; font-weight: 600; color: var(--muted);
  padding: 8px 12px 8px 0; border-bottom: 1px solid var(--ink); white-space: nowrap; }
table.data td { padding: 10px 12px 10px 0; border-bottom: 1px solid var(--rule);
  vertical-align: top; }
table.data .n { text-align: right; white-space: nowrap; }
table.data tr.group td { padding-top: 18px; font-size: 12px; font-weight: 600;
  color: var(--muted); border-bottom: 1px solid var(--rule); }
td.good { font-weight: 500; min-width: 180px; }
td.where { font-weight: 600; color: var(--accent); }
.tag { display: inline-block; margin-left: 6px; padding: 0 6px; font-size: 11px; font-weight: 600;
  line-height: 18px; border: 1px solid currentColor; vertical-align: 1px; white-space: nowrap; }
.tag.changed { color: var(--notice); }
.close-note { color: var(--notice); font-weight: 600; }
.sub-note { display: block; font-size: 12px; color: var(--muted); font-weight: 400; }
td.up { color: var(--warn); font-weight: 600; }
.signal-on { color: var(--warn); font-weight: 600; }

.meter { display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; }
.dots { display: inline-grid; grid-template-columns: repeat(10, 6px); gap: 2px; }
.dots i { width: 6px; height: 12px; background: var(--rule); }
.dots i.on { background: var(--ink); }
.dots i.maybe { background: var(--rule-strong); }
.meter span { font-size: 13px; color: var(--muted); }
.weak { font-size: 13px; color: var(--notice); }
.none { color: var(--faint); }

.diverge td.bar { padding: 0 12px; }
.axis { position: relative; height: 10px; }
.axis::before { content: ""; position: absolute; left: 50%; top: -4px; bottom: -4px;
  width: 1px; background: var(--ink); }
.axis .neg, .axis .pos { position: absolute; top: 1px; height: 8px; }
.axis .neg { right: 50%; background: var(--accent); }
.axis .pos { left: 50%; background: var(--rule-strong); }

ul.changes { list-style: none; margin: 0; padding: 0; }
ul.changes li { padding: 12px 0; border-bottom: 1px solid var(--rule); font-size: 14px; }
ul.changes b { display: block; font-size: 15px; }

footer { margin-top: 48px; padding-top: 20px; border-top: 2px solid var(--ink);
  font-size: 13px; color: var(--muted); }
footer p { margin: 0 0 8px; }
details { border-bottom: 1px solid var(--rule); }
summary { cursor: pointer; padding: 12px 0; font-weight: 600; color: var(--ink); font-size: 14px; }
details ul { margin: 0 0 16px; padding-left: 18px; }
details li { margin-bottom: 8px; }

@media (max-width: 760px) {
  .page { padding: 24px 16px 48px; }
  .masthead { display: block; }
  .meta { text-align: left; margin-top: 8px; }
  .lead { grid-template-columns: 1fr; gap: 28px; padding: 24px 0; }
  .answer { font-size: 36px; }
  .figures { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .figure { padding-right: 12px; }
  .figure + .figure { padding-left: 12px; }
  .figure:nth-child(3) { padding-left: 0; border-left: 0; }
  .figure:nth-child(n+3) { border-top: 1px solid var(--rule); }
  .opt { display: none; }
  /* 좁은 화면에서는 표의 줄을 쌓는다: 상품 이름, 그 아래 곳과 가격, 맨 아래 가능성 */
  table.data thead { display: none; }
  table.data, table.data tbody { display: block; }
  table.data tr { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 12px;
    padding: 12px 0; border-bottom: 1px solid var(--rule); }
  table.data td { display: block; padding: 0; border: 0; }
  table.data td.good { flex-basis: 100%; min-width: 0; font-weight: 600; }
  table.data td.cat { flex-basis: 100%; font-size: 12px; color: var(--muted); }
  table.data td.chance { flex-basis: 100%; margin-top: 6px; }
  table.data td.n { text-align: left; }
  table.data td.opt { display: none; }
  table.data td .sub-note { display: inline; margin-left: 6px; }
  table.data tr.group { display: block; padding: 20px 0 4px; }
  table.data tr.group td { padding: 0; }
}
@media print {
  body { background: #fff; }
  .page { padding: 0; }
  details { border: 0; }
  details > *:not(summary) { display: block; }
}
"""


NOT_SAID = '<span class="none">말하지 않음</span>'
EMPTY = "고른 상품과 보는 것에 맞는 답이 이번 조사에는 없다."


def _e(x: Any) -> str:
    return escape(str(x))


def _won(x: float) -> str:
    return f"{x:,.0f}원"


def meter(chance: dict[str, Any]) -> str:
    """'다음 조사에도 맞을 가능성' 점 막대. lo칸은 칠하고 lo~hi칸은 옅게 칠한다."""
    if chance["text"] is None:
        return '<span class="none">-</span>'
    if chance["lo"] is None:
        return f'<span class="weak">{_e(chance["text"])}</span>'
    lo, hi = chance["lo"], chance["hi"]
    dots = "".join(
        '<i class="on"></i>' if k < lo else '<i class="maybe"></i>' if k < hi else "<i></i>"
        for k in range(10)
    )
    label = _e(chance["text"])
    return (
        f'<span class="meter"><span class="dots" role="img" aria-label="{label}">{dots}</span>'
        f"<span>{label}</span></span>"
    )


def _masthead(v: dict[str, Any]) -> str:
    t = v["timeliness"]
    age = f" · 오늘까지 <b>{t['age_days']}일</b>" if t else ""
    notice = ""
    if v["delayed"]:
        notice = f'<p class="notice">{_e(v["delayed"])}.</p>'
    elif t and t.get("overdue"):
        notice = (
            f'<p class="notice">다음 조사 예상일({_e(t["next_expected"])})이 지났는데'
            " 새 자료가 아직 없다. 아래 숫자는 마지막 조사 기준이다.</p>"
        )
    return (
        '<header><div class="masthead"><div>'
        f'<div class="eyebrow">가격 브리프 · {_e(" · ".join(v["purposes"]))}</div>'
        f"<h1>{_e(v['title'])}</h1></div>"
        f'<p class="meta"><b>{_e(v["date"])}</b> 조사{age}<br>'
        f"{_e(v['scope'])} · 상품 {v['goods']}개</p></div>{notice}</header>"
    )


def _lead(v: dict[str, Any]) -> str:
    b = v["basket"]
    if not b:
        return ""
    pick = b["pick"]
    if pick:
        left = (
            '<div><p class="kicker">한 곳에서 다 산다면</p>'
            f'<p class="answer">{_e(pick["chain"])}</p>'
            f'<p class="sub">가격이 있는 {pick["goods"]}개를 상품마다 가장 싼 곳에서 산 것보다 '
            f'<b class="num">{pick["ratio"]:+.1%}</b>, '
            f'<span class="num">{_won(pick["extra"])}</span>'
            " 더 든다.</p>"
            f'<p class="fine">합계 {_won(pick["total"])} · 상품마다 가장 싼 곳에서 사면'
            f" {_won(pick['best'])}. 진열 소매가 기준이며 할인·배송비는 넣지 않았다.</p></div>"
        )
    else:
        left = (
            '<div><p class="kicker">한 곳에서 다 산다면</p>'
            '<p class="sub">구독 상품의 70% 넘게 가격이 있는 체인이 없어 고르지 않았다.</p></div>'
        )
    top = max((r["ratio"] for r in b["rows"]), default=0) or 1
    rows = []
    for r in b["rows"]:
        cls = "pick" if pick and r["chain"] == pick["chain"] else ""
        if r["cover"] < 0.7:
            cls += " thin"
        width = max(r["ratio"] / top, 0) * 100
        rows.append(
            f'<tr class="{cls.strip()}"><td class="name">{_e(r["chain"])}</td>'
            f'<td class="bar"><div class="track"><div class="fill" style="width:{width:.1f}%">'
            f'</div></div></td><td class="n">{r["ratio"]:+.1%}</td>'
            f'<td class="cover n">{r["goods"]}/{b["of"]}개</td></tr>'
        )
    right = (
        '<table class="bars"><caption>체인 한 곳에서 다 살 때 상품마다 가장 싼 곳보다 더 드는'
        " 비율"
        " (오른쪽은 그 체인에 가격이 있는 상품 수)</caption>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )
    return f'<section class="lead" style="padding-top:32px">{left}{right}</section>'


def _chance_note(chance: dict[str, Any]) -> str:
    return f'<div class="note">다음 조사에도 가장 쌀 가능성<br>{meter(chance)}</div>'


def _figures(v: dict[str, Any]) -> str:
    rows = v["rows"]
    figs = []
    if rows:
        kept = [r for r in rows if not r["changed"]]
        note = ""
        if kept and kept[0]["chance"]["text"]:
            note = _chance_note(kept[0]["chance"])
        figs.append(
            '<div class="figure"><div class="label">두 조사 연속 같은 곳이 최저</div>'
            f'<div class="value num">{len(kept)}<small> / {len(rows)}개</small></div>{note}</div>'
        )
        changed = [r for r in rows if r["changed"]]
        note = ""
        if changed and changed[0]["chance"]["text"]:
            note = _chance_note(changed[0]["chance"])
        figs.append(
            '<div class="figure"><div class="label">이번에 가장 싼 곳이 바뀜</div>'
            f'<div class="value num">{len(changed)}<small>개</small></div>{note}</div>'
        )
        close = sum(r["close"] for r in rows)
        figs.append(
            '<div class="figure"><div class="label">2위와 1% 미만 차이</div>'
            f'<div class="value num">{close}<small>개</small></div>'
            '<div class="note">어디서 사도 거의 같다</div></div>'
        )
    if v["watch"]:
        rises = v["rises"]
        note = (
            f'<div class="note">가장 크게: {_e(rises[0]["name"])} {rises[0]["change"]:+.1%}</div>'
            if rises
            else ""
        )
        figs.append(
            '<div class="figure"><div class="label">직전 조사보다 5% 넘게 오름</div>'
            f'<div class="value num">{len(rises)}<small>건</small></div>{note}</div>'
        )
    return f'<div class="figures">{"".join(figs)}</div>' if figs else ""


def _gap(r: dict[str, Any]) -> str:
    if r["gap"] is None:
        return '<span class="none">-</span>'
    note = [f"2위 {_e(r['runner'])}"] if r["runner"] else []
    if r["close"]:
        note.append('<span class="close-note">차이 작음</span>')
    sub = f'<span class="sub-note">{" · ".join(note)}</span>' if note else ""
    return f"{_won(r['gap'])} ({r['gap_ratio']:.1%}){sub}"


def _regular(below: float | None) -> str:
    if below is None:
        return '<span class="none">-</span>'
    if abs(below) < 0.005:
        return "같음"
    return f"{abs(below):.0%} {'낮음' if below > 0 else '높음'}"


def _cheapest(v: dict[str, Any]) -> str:
    if not v["rows"]:
        return ""
    body, group = [], None
    for r in v["rows"]:
        if r["category"] != group:
            group = r["category"]
            body.append(f'<tr class="group"><td colspan="6">{_e(group or "분류 없음")}</td></tr>')
        tags = ""
        if r["changed"]:
            tags += '<span class="tag changed">이번에 바뀜</span>'
        note = [f"{r['chain_count']}곳 비교"] if r["chain_count"] else []
        if r["sale"]:
            note.append("세일 표기")
        chains = f'<span class="sub-note">{" · ".join(note)}</span>' if note else ""
        body.append(
            f'<tr><td class="good">{_e(r["name"])}</td>'
            f'<td class="where">{_e(", ".join(r["chains"]))}{tags}</td>'
            f'<td class="n">{_won(r["price"])}{chains}</td>'
            f'<td class="n gap">{_gap(r)}</td>'
            f"<td class=chance>{meter(r['chance'])}</td>"
            f'<td class="n opt">{_regular(r["regular_below"])}</td></tr>'
        )
    return (
        "<section><h2>상품별 가장 싼 곳</h2>"
        f'<p class="desc">{_e(v["scope_note"])}.</p>'
        '<div class="table-wrap"><table class="data"><thead><tr>'
        '<th>상품</th><th>가장 싼 곳</th><th class="n">가격</th>'
        '<th class="n opt">2위보다 싼 만큼</th><th>다음 조사에도 가장 쌀 가능성</th>'
        '<th class="n opt">그곳 평소 가격보다</th>'
        f"</tr></thead><tbody>{''.join(body)}</tbody></table></div></section>"
    )


def _rises(v: dict[str, Any]) -> str:
    if not v["watch"]:
        return ""
    if not v["rises"]:
        return (
            "<section><h2>오른 가격</h2>"
            '<p class="desc">고른 상품에서 직전 조사보다 5% 넘게 오른 가격이 없다.</p></section>'
        )
    body = "".join(
        f'<tr><td class="good">{_e(r["name"])}</td><td>{_e(r["chain"])}</td>'
        f'<td class="n opt">{_won(r["before"])}</td><td class="n">{_won(r["now"])}</td>'
        f'<td class="n up">{r["change"]:+.1%}</td>'
        f"<td class=chance>{meter(r['chance']) if r['chance']['text'] else NOT_SAID}</td></tr>"
        for r in v["rises"]
    )
    return (
        "<section><h2>오른 가격</h2>"
        '<p class="desc">같은 체인의 직전 조사 가격보다 5% 넘게 오른 것.</p>'
        '<div class="table-wrap"><table class="data"><thead><tr>'
        '<th>상품</th><th>체인</th><th class="n opt">직전 조사</th><th class="n">이번 조사</th>'
        '<th class="n">변화</th><th>오른 값이 유지될 가능성</th>'
        f"</tr></thead><tbody>{body}</tbody></table></div></section>"
    )


def _costs(v: dict[str, Any]) -> str:
    """원가 압력 (AN-0013 S5). 구독 상품 분류와 이어지는 수입물가 품목만."""
    if not v["costs"]:
        return ""
    rows = []
    for c in v["costs"]:
        change = f"{c['change']:+.1%}" if c["change"] is not None else "-"
        material = (
            ""
            if c["material"] == c["name"]
            else f'<span class="sub-note">{_e(c["material"])}</span>'
        )
        if c["active"]:
            signal = (
                f'<span class="signal-on">켜짐</span>'
                f'<span class="sub-note">{_e(c["start"])}에 6개월 {c["start_change"]:+.1%},'
                f" {_e(c['until'])}까지</span>"
            )
            chance = meter(c["chance"])
        else:
            signal = '<span class="none">꺼짐</span>'
            chance = '<span class="none">-</span>'
        rows.append(
            f'<tr><td class="good">{_e(c["name"])}{material}</td>'
            f'<td class="n">{change}<span class="sub-note">{_e(c["last"])}</span></td>'
            f"<td>{signal}</td>"
            f'<td class="opt">{_e("·".join(c["items"]))}</td>'
            f"<td class=chance>{chance}</td></tr>"
        )
    return (
        "<section><h2>원가 압력</h2>"
        '<p class="desc">원료의 수입물가(원화기준)가 6개월 새 15% 넘게 오르면 신호가 켜진다.'
        " 가능성은 그 뒤 12개월 안에 짝지은 품목의 물가가 전체 물가보다 3% 넘게 더 오른"
        " 비율이다. 품목군 평균이라 상품 하나의 가격을 말하지 않는다.</p>"
        '<div class="table-wrap"><table class="data"><thead><tr>'
        '<th>원료 (수입물가)</th><th class="n">6개월 변화</th><th>신호</th>'
        '<th class="opt">짝지은 품목</th><th>12개월 안에 더 오를 가능성</th>'
        f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>"
    )


def _substitutes(v: dict[str, Any]) -> str:
    if not v["substitute"]:
        return ""
    if not v["substitutes"]:
        return (
            '<section><h2>대체 상품</h2><p class="desc">고른 상품에 단위가격을 비교할 분류'
            "(같은 기준량 상품 3개 이상)가 없다.</p></section>"
        )
    body = "".join(
        f'<tr><td class="cat">{_e(s["category"])}<span class="sub-note">{_e(s["unit"])}</span></td>'
        f'<td class="good">{_e(", ".join(s["names"]))}</td>'
        f'<td class="n">{s["unit_price"]:,.1f}원</td><td class="n opt">{s["of"]}개</td>'
        f"<td class=chance>{meter(s['chance'])}</td></tr>"
        for s in v["substitutes"]
    )
    return (
        "<section><h2>대체 상품</h2>"
        '<p class="desc">같은 분류·같은 기준량에서 단위가격이 가장 싼 상품. 품질과 브랜드는 다를'
        " 수 있다.</p>"
        '<div class="table-wrap"><table class="data"><thead><tr>'
        '<th>분류</th><th>단위가격이 가장 싼 상품</th><th class="n">단위가격</th>'
        '<th class="n opt">비교한 상품</th><th>다음 조사에도 가장 쌀 가능성</th>'
        f"</tr></thead><tbody>{body}</tbody></table></div></section>"
    )


def _positions(v: dict[str, Any]) -> str:
    if not v["positions"]:
        return ""
    top = max(abs(p["ratio"]) for p in v["positions"]) or 1
    body = []
    for p in v["positions"]:
        width = abs(p["ratio"]) / top * 50
        side = "neg" if p["ratio"] < 0 else "pos"
        word = "쌈" if p["ratio"] < 0 else "비쌈"
        body.append(
            f'<tr><td class="name">{_e(p["chain"])}</td><td class="bar"><div class="axis">'
            f'<div class="{side}" style="width:{width:.1f}%"></div></div></td>'
            f'<td class="n">{abs(p["ratio"]):.1%} {word}</td></tr>'
        )
    note = f'<p class="desc">{_e(v["lowest_chain"])}</p>' if v["lowest_chain"] else ""
    return (
        "<section><h2>체인 위치</h2>"
        '<p class="desc">고른 상품이 아니라 조사한 모든 상품에서, 상품마다 체인 간 중앙값과'
        " 비교한 평균.</p>"
        f'<table class="bars diverge"><tbody>{"".join(body)}</tbody></table>{note}</section>'
    )


def _changes(v: dict[str, Any]) -> str:
    changed = [r for r in v["rows"] if r["changed"]]
    if not changed:
        return ""
    items = "".join(f"<li><b>{_e(r['name'])}</b>{_e(r['why'])}</li>" for r in changed)
    return (
        "<section><h2>가장 싼 곳이 바뀐 상품</h2>"
        '<p class="desc">직전 조사와 가장 싼 곳이 달라, 다음 조사에도 가장 쌀 가능성이'
        " 두 조사 연속인 상품보다 낮다.</p>"
        f'<ul class="changes">{items}</ul></section>'
    )


def _footer(v: dict[str, Any]) -> str:
    parts = []
    if v["varied"]:
        parts.append(
            f"<p>{_e('·'.join(v['varied']))} 가격은 점포마다 달라 조사한 점포 기준이다.</p>"
        )
    parts.append(
        "<p>'가능성'은 지난 자료로 되짚어 본 적중률이다. 진하게 칠한 칸은 95% 구간의 아래쪽,"
        " 옅게 칠한 칸은 위쪽까지다. 나머지 숫자는 조사일의 값이다.</p>"
    )
    evidence = "".join(
        f"<li><b>{_e(p['name'])}</b> ({_e(p['label'])}): {_e(p['text'])}.</li>"
        for p in v["predictions"]
    )
    if v["observations"]:
        evidence += (
            "<li>관측(조사일의 값, 앞으로를 말하지 않는다): "
            f"{_e(', '.join(v['observations']))}.</li>"
        )
    parts.append(f"<details><summary>숫자의 근거</summary><ul>{evidence}</ul></details>")
    if v["unanswered"]:
        missing = "".join(
            f"<li><b>{_e(m['name'])}</b>: {_e('; '.join(m['reasons']))}</li>"
            for m in v["unanswered"]
        )
        parts.append(
            f"<details><summary>답하지 못한 것 {len(v['unanswered'])}개</summary>"
            f"<ul>{missing}</ul></details>"
        )
    if v["provenance"]:
        parts.append(f'<p style="margin-top:16px">출처: {_e(v["provenance"])}</p>')
    if v["cost_source"]:
        parts.append(f"<p>원가 출처: {_e(v['cost_source'])}</p>")
    return f"<footer>{''.join(parts)}</footer>"


def render_html(v: dict[str, Any]) -> str:
    """자료 모형(subscriptions.view) 하나를 HTML 문서 한 장으로."""
    if v["rows"] or v["rises"] or v["substitutes"] or v["positions"] or v["costs"]:
        body = (
            _lead(v) + _figures(v) + _cheapest(v) + _rises(v) + _costs(v) + _substitutes(v)
            + _positions(v) + _changes(v)
        )  # fmt: skip
    else:
        body = f'<section><p class="desc">{EMPTY}</p></section>'
    summary = " ".join(headline(v))
    return (
        '<!DOCTYPE html>\n<html lang="ko"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_e(v['title'])} · {_e(v['date'])} 가격 브리프</title>"
        f'<meta name="description" content="{_e(summary)}">'
        f'<link rel="stylesheet" href="{FONT}"><style>{CSS}</style></head>'
        f'<body><main class="page">{_masthead(v)}{body}{_footer(v)}</main></body></html>\n'
    )
