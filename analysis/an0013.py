# %% [markdown]
# # AN-0013: 원자재 원화 가격이 크게 오르면, 그 원자재로 만드는 품목의 물가가 몇 달 뒤 더 오르나
#
# 기록: docs/analysis/0013-cost-pressure-to-cpi.md (짝, 사건, 맞음, 기준선, 등급은 결과 전에 적었다)
# 데이터: Neon cost_series (ADR-0024). 읽기 전용으로 접속한다.
# 출처: World Bank Commodity Price Data, 한국은행 ECOS(환율, 수입물가지수), 국가데이터처 소비자물가지수
#
# `uv run python an0013.py`           Neon 자료로 결과
# `uv run python an0013.py --selftest` 만든 자료로 계산만 확인 (DB 접속 없음)

# %%
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
pd.set_option("display.width", 200)

FX = "731Y004:0000001/0000100"
TOTAL = "901Y009:0"
CPI = {
    "밀가루": "A01108", "국수": "A01109", "라면": "A01110", "두부": "A01112", "부침가루": "A01114",
    "빵": "A01116", "파스타면": "A01118", "수입쇠고기": "A01202", "돼지고기": "A01203",
    "닭고기": "A01204", "달걀": "A01405", "식용유": "A01502", "초콜릿": "A01801", "사탕": "A01802",
    "아이스크림": "A01804", "비스킷": "A01805", "스낵과자": "A01806", "설탕": "A01808",
    "물엿": "A01811", "간장": "A01905", "된장": "A01906", "커피": "A02101", "주스": "A02201",
}  # fmt: skip
COFFEE = "Coffee (Arabica, Robusta 평균)"
WHEAT_ITEMS = ["밀가루", "부침가루", "국수", "라면", "파스타면", "빵", "비스킷"]
SOY_ITEMS = ["두부", "된장", "간장", "식용유"]
S4 = {
    "Wheat, US HRW": WHEAT_ITEMS,
    "Soybeans": SOY_ITEMS,
    "Maize": ["물엿"],
    "Sugar, world": ["설탕"],
}
S4B = {"Maize": ["돼지고기", "닭고기", "달걀"]}
S4X = {
    "Palm oil": ["라면", "스낵과자"], "Sugar, world": ["사탕", "아이스크림"], "Cocoa": ["초콜릿"],
    COFFEE: ["커피"], "Beef **": ["수입쇠고기"], "Orange": ["주스"],
}  # fmt: skip
S5 = {
    "401Y015:101112AA/W": [*WHEAT_ITEMS, "물엿"],  # 맥류및잡곡
    "401Y015:101113AA/W": SOY_ITEMS,  # 콩류
    "401Y015:301141AA/W": ["설탕"],  # 원당
}
# 묶음 → (짝, 사건 기준, 원동력 종류, 이름, 최고 등급)
FAMILIES = {
    "S4": (
        S4,
        0.20,
        "krw",
        "원자재 원화 가격 급등 → 원료 품목 물가 (판정 짝)",
        "검증됨",
    ),
    "S4b": (
        S4B,
        0.20,
        "krw",
        "옥수수 원화 가격 급등 → 축산물 물가 (사료 경로)",
        "검증됨",
    ),
    "S4x": (
        S4X,
        0.20,
        "krw",
        "원자재 원화 가격 급등 → 품목 물가 (탐색 짝)",
        "근거 약함",
    ),
    "S5": (S5, 0.15, "index", "수입물가 품목 급등 → 원료 품목 물가", "검증됨"),
}
START, END = pd.Period("2010-07", "M"), pd.Period("2025-11", "M")
RISE, HORIZON, LOOKBACK, QUIET = 1.03, 12, 6, 12
STANDARD, MIN_EVENTS, MIN_YEARS, BOOT = 0.5, 10, 5, 2000
YEARS = list(range(START.year, END.year + 1))


def needed_series() -> list[str]:
    wb = {d for fam in (S4, S4B, S4X) for d in fam} - {COFFEE} | {
        "Coffee, Arabica",
        "Coffee, Robusta",
    }
    return sorted(wb | set(S5) | {FX, TOTAL} | {f"901Y009:{c}" for c in CPI.values()})


def load_neon() -> pd.DataFrame:
    from dotenv import dotenv_values
    from sqlalchemy import bindparam, create_engine, text

    from flowdeck.db import sqlalchemy_url

    url = dotenv_values(HERE.parent / "backend" / ".env.neon")["DATABASE_URL"]
    q = text(
        "select series, period, value from cost_series where series in :s"
    ).bindparams(bindparam("s", expanding=True))
    with create_engine(sqlalchemy_url(url)).connect() as c:
        c.execute(text("set transaction read only"))
        df = pd.read_sql(q, c, params={"s": needed_series()})
    df["period"] = pd.PeriodIndex(pd.to_datetime(df.period), freq="M")
    return df.pivot_table(
        index="period", columns="series", values="value", aggfunc="first"
    )


def driver_series(wide: pd.DataFrame, name: str, kind: str) -> pd.Series:
    if kind == "index":
        return wide[name]
    usd = (
        wide[["Coffee, Arabica", "Coffee, Robusta"]].mean(axis=1, skipna=False)
        if name == COFFEE
        else wide[name]
    )
    return usd * wide[FX]


def find_events(p: pd.Series, threshold: float) -> tuple[list[pd.Period], dict]:
    """사건 시작 달과 6개월 변화. 사건 시작 뒤 12개월은 새 사건으로 보지 않는다."""
    events, change = [], {}
    m = START
    while m <= END:
        a, b = p.get(m), p.get(m - LOOKBACK)
        if pd.notna(a) and pd.notna(b) and b > 0:
            change[m] = a / b - 1
            if change[m] >= threshold and not any(m - QUIET <= e < m for e in events):
                events.append(m)
        m += 1
    return events, change


def judge(r: pd.Series, m: pd.Period) -> tuple[bool, int | None] | None:
    """R이 m+1 ~ m+12 중 한 달이라도 R(m)의 1.03배 이상이면 맞음. m, m+12가 없으면 판정 안 함."""
    base, last = r.get(m), r.get(m + HORIZON)
    if pd.isna(base) or pd.isna(last):
        return None
    for k in range(1, HORIZON + 1):
        v = r.get(m + k)
        if pd.notna(v) and v / base >= RISE:
            return True, k
    return False, None


def judgments(wide: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows, ev_rows = [], []
    for fam, (pairs, thr, kind, _, _) in FAMILIES.items():
        for drv, items in pairs.items():
            p = driver_series(wide, drv, kind)
            events, change = find_events(p, thr)
            ev_rows += [
                {"묶음": fam, "원동력": drv, "m": e, "6개월 변화": change[e]}
                for e in events
            ]
            for item in items:
                r = wide[f"901Y009:{CPI[item]}"] / wide[TOTAL]
                for m in change:  # 원동력이 m-6, m에 있는 달
                    is_event = m in events
                    if not is_event and any(m - QUIET <= e <= m for e in events):
                        continue
                    j = judge(r, m)
                    rows.append({
                        "묶음": fam, "원동력": drv, "품목": item, "m": m, "연도": m.year,
                        "사건": is_event, "판정": j is not None,
                        "맞음": bool(j and j[0]), "개월": j[1] if j else None,
                    })  # fmt: skip
    return pd.DataFrame(rows), pd.DataFrame(ev_rows)


def summarize(
    d: pd.DataFrame, counts: dict[int, int] | None = None
) -> tuple[float, float] | None:
    """(맞은 비율, 가중 기준선). counts는 재표본에서 연도별로 뽑힌 횟수."""
    w = (
        d["연도"].map(counts).fillna(0)
        if counts is not None
        else pd.Series(1.0, index=d.index)
    )
    d = d.assign(w=w)
    ev, base = d[d["사건"]], d[~d["사건"]]
    if ev.w.sum() == 0:
        return None
    rate = (ev.w * ev["맞음"]).sum() / ev.w.sum()
    ev_w = ev.groupby(["원동력", "품목"]).w.sum()
    b = (
        base.assign(h=base.w * base["맞음"])
        .groupby(["원동력", "품목"])[["h", "w"]]
        .sum()
    )
    b = (b.h / b.w).reindex(ev_w.index)
    ok = b.notna() & (ev_w > 0)
    baseline = (b[ok] * ev_w[ok]).sum() / ev_w[ok].sum() if ok.any() else np.nan
    return rate, baseline


def boot(d: pd.DataFrame, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    rates, diffs = [], []
    while len(rates) < BOOT:
        draw = rng.choice(YEARS, size=len(YEARS), replace=True)
        counts = pd.Series(draw).value_counts().to_dict()
        s = summarize(d, counts)
        if s is None:
            continue
        rates.append(s[0])
        diffs.append(s[0] - s[1])
    return np.array(rates), np.array(diffs)


def grade(low, diff_low, rate, n_events, n_years, cap) -> str:
    g = "탈락"
    if rate >= STANDARD:
        g = "근거 약함"
        if (
            low >= STANDARD
            and diff_low > 0
            and n_events >= MIN_EVENTS
            and n_years >= MIN_YEARS
        ):
            g = "검증됨"
    return "근거 약함" if cap == "근거 약함" and g == "검증됨" else g


def report(wide: pd.DataFrame) -> None:
    rows, events = judgments(wide)
    print("사건 시작")
    for fam in FAMILIES:
        e = events[events["묶음"] == fam]
        print(
            f"  {fam}: "
            + ", ".join(
                f"{r.원동력} {r.m} (+{r['6개월 변화']:.0%})" for _, r in e.iterrows()
            )
        )
    table = []
    for fam, (_, _, _, name, cap) in FAMILIES.items():
        d = rows[(rows["묶음"] == fam)]
        dropped = int((d["사건"] & ~d["판정"]).sum())
        d = d[d["판정"]]
        ev = d[d["사건"]]
        n_events = ev[["원동력", "m"]].drop_duplicates().shape[0]
        n_years = ev["연도"].nunique()
        s = summarize(d)
        if s is None:
            table.append(
                {
                    "신호": fam,
                    "이름": name,
                    "등급": "탈락",
                    "판정 수": 0,
                    "판정 안 함": dropped,
                }
            )
            continue
        rate, baseline = s
        rates, diffs = boot(d, np.random.default_rng(0))
        low, high = np.percentile(rates, [2.5, 97.5])
        dlow, dhigh = np.percentile(diffs, [2.5, 97.5])
        p = (int((diffs <= 0).sum()) + 1) / (BOOT + 1)
        hits = ev[ev["맞음"]]["개월"].astype(float)
        table.append({
            "신호": fam, "이름": name, "등급": grade(low, dlow, rate, n_events, n_years, cap),
            "맞은 비율": rate, "구간": (low, high), "기준선": baseline, "차이 구간": (dlow, dhigh),
            "p": round(p, 4), "판정 수": len(ev), "사건": n_events, "연도": n_years,
            "기준선 판정": int((~d["사건"]).sum()), "판정 안 함": dropped,
            "시차 중앙값": hits.median() if len(hits) else None,
            "시차 사분위": tuple(hits.quantile([0.25, 0.75])) if len(hits) else None,
            "4~7개월": hits.between(4, 7).mean() if len(hits) else None,
        })  # fmt: skip
    print()
    for t in table:
        print(t)
    print("\n대장 행")
    for t in table:
        if "맞은 비율" not in t:
            continue
        lo, hi = t["구간"]
        dl, dh = t["차이 구간"]
        print(
            f"| {t['신호']} | {t['이름']} | {t['등급']} | {t['맞은 비율']:.1%} | {lo:.1%}~{hi:.1%} | 50% |"
            f" {t['기준선']:.1%} | {dl * 100:+.1f}~{dh * 100:+.1f}%p | {t['p']} | {t['판정 수']:,} |"
            f" {t['연도']} | 연도 |"
        )
    print("\n짝별 (사건 판정만)")
    ev = rows[rows["사건"] & rows["판정"]]
    base = rows[~rows["사건"] & rows["판정"]]
    by = ev.groupby(["묶음", "원동력", "품목"])["맞음"].agg(["mean", "size"])
    by["기준선"] = base.groupby(["묶음", "원동력", "품목"])["맞음"].mean()
    print(by.round(3).to_string())
    print("\n원동력별")
    print(
        ev.groupby(["묶음", "원동력"])["맞음"]
        .agg(["mean", "size"])
        .round(3)
        .to_string()
    )
    first = {k: wide[f"901Y009:{c}"].first_valid_index() for k, c in CPI.items()}
    late = {k: str(v) for k, v in first.items() if v is None or v > START - LOOKBACK}
    print("\n2010-01 뒤에 생긴 품목:", late or "없음")


def selftest() -> None:
    """만든 자료: 밀이 2012-01, 2018-01에 40% 뛰고 밀가루가 5개월 뒤 5% 더 오른다."""
    rng = np.random.default_rng(1)
    idx = pd.period_range("2010-01", "2026-11", freq="M")
    wide = pd.DataFrame(index=idx)
    for s in needed_series():
        wide[s] = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
    wide[FX] = 1200.0
    for at in ("2012-01", "2018-01"):
        wide["Wheat, US HRW"] *= np.where(idx >= pd.Period(at, "M"), 1.4, 1.0)
    flour = "901Y009:A01108"
    steps = sum(
        (idx >= pd.Period(at, "M")).astype(int) for at in ("2012-06", "2018-06")
    )
    wide[flour] = wide[TOTAL] * (1 + 0.05 * steps)
    rows, events = judgments(wide)
    wheat = (
        events[(events["묶음"] == "S4") & (events["원동력"] == "Wheat, US HRW")]
        .m.astype(str)
        .tolist()
    )
    assert {"2012-01", "2018-01"} <= set(wheat), wheat
    hit = rows[
        (rows["품목"] == "밀가루") & rows["사건"] & (rows["원동력"] == "Wheat, US HRW")
    ]
    assert hit["맞음"].all(), hit
    report(wide)
    print("\nselftest 통과")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else report(load_neon())
