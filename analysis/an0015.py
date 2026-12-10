# %% [markdown]
# # AN-0015: 처음 보는 과거 자료로 브리프 카드 블라인드 시험 (평가)
#
# 기록: docs/analysis/0015-blind-holdout.md (규칙과 통과 기준은 결과 전에 적었다)
# 자료: an0015_fetch.py가 받은 참가격 2021-01 ~ 2024-10 (data/an0015_obs.parquet, 커밋하지 않음)
#
# AN-0010 스크립트(판정, 기준선, 조사일 블록 부트스트랩, 등급)를 고치지 않고 그대로 돌린다.
# 자료 읽는 부분만 바꾼다. C4'는 AN-0008 뒤 조사일 한 쌍으로 정의한 신호라 돌리지 않는다.
#
#   uv run python an0015.py          블라인드 기간
#   uv run python an0015.py --neon   하네스 확인: 지금 관측 테이블로
#                                    AN-0010 수치가 그대로 나와야 한다

# %%
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
NEON = "--neon" in sys.argv
OBS = HERE / "data" / "an0015_obs.parquet"

src = (HERE / "an0010.py").read_text()
head = src[: src.index("# %% [markdown]\n# ## C4'")]

# 자료 읽는 부분: obs 대신 블라인드 자료. 상품 정보(price_products)는 AN-0010과 같은 표를 읽는다
query = "select survey_date, chain, good_id, price from price_observations"
load = f'obs = pd.read_sql(text("{query}"), c)'
assert load in head
if not NEON:
    head = head.replace(
        load, "obs = pd.read_parquet(OBS)[['survey_date', 'chain', 'good_id', 'price']]"
    )

# evaluate가 받는 판정 표를 가로챈다 (공동 1위, 이동 블록 보조 계산용)
signature = "def evaluate(name: str, ev: pd.DataFrame, threshold: float) -> dict:\n"
assert signature in head
head = head.replace(signature, signature + "    CAPTURE[name] = ev.copy()\n")
# E1 판정 행에 다음 조사 최저가 공동 1위인지 더한다 (AN-0014와 같다)
row = 'rows.append({"d": d, "hit": int(bool(winners & best)), "base": int(bool(habit_set & best))})'
assert row in head
head = head.replace(row, row[:-2] + ', "tie": int(len(best) > 1)})')

# 보정 판단용으로 구간을 반올림 전 값으로도 남긴다 (표시만 바꾼다)
shown = '"구간": f"{lo:.3f}~{hi:.3f}",'
assert shown in head
head = head.replace(shown, shown + ' "lo": lo, "hi": hi,')

ns: dict = {"__file__": str(HERE / "an0010.py"), "CAPTURE": {}, "OBS": OBS}
exec(compile(head, "an0010_frozen", "exec"), ns)
results = pd.DataFrame(ns["results"])
print()
print(results.drop(columns=["lo", "hi"]).to_string(index=False))

# 보정: 카드 목록이 말하는 적중률이 블라인드 95% 구간 안에 드나 (주 시험 셋)
STATED = {"C1 ": 0.754, "C1b": 0.847, "E1 ": 0.814}
print()
for _, r in results.iterrows():
    stated = next((v for k, v in STATED.items() if r["카드"].startswith(k)), None)
    if stated is not None:
        inside = r["lo"] <= stated <= r["hi"]
        print(
            f"{r['카드']}: 말한 적중률 {stated:.3f}, 구간 {r['lo']:.4f}~{r['hi']:.4f} → "
            f"{'안' if inside else '밖'}"
        )

# %% 보조: 공동 1위를 틀림으로 칠 때, 3개 조사일 이동 블록 차이 구간 (등급에 쓰지 않는다)


def moving_block(by: pd.DataFrame, length: int = 3, boot: int = 2000, seed: int = 0):
    rng = np.random.default_rng(seed)
    n = len(by)
    hit, judged, base = by.hit.values, by.n.values, by.base.values
    blocks = int(np.ceil(n / length))
    diffs = []
    for _ in range(boot):
        starts = rng.integers(0, n - length + 1, blocks)
        idx = np.concatenate([np.arange(s, s + length) for s in starts])[:n]
        diffs.append((hit[idx].sum() - base[idx].sum()) / judged[idx].sum())
    return np.percentile(diffs, [2.5, 97.5])


next_min, habit = ns["next_min"], ns["habit"]
strict = {
    "C1 이번 조사 최저가 체인": (ns["now_min"], ns["judge"]),
    "C1b 두 조사 연속 최저가 체인": (ns["named_b"], ns["judge_b"]),
}
print()
for name, ev in ns["CAPTURE"].items():
    if not name.startswith(("C1", "E1")):
        continue
    by = (
        ev.groupby("d")
        .agg(hit=("hit", "sum"), base=("base", "sum"), n=("hit", "size"))
        .sort_index()
    )
    lo, hi = moving_block(by)
    if name in strict:
        named, judge = strict[name]
        ties = next_min[judge].sum(axis=1) > 1
        hit = (named & next_min)[judge].any(axis=1)
        base = (habit & next_min)[judge].any(axis=1)
    else:
        ties, hit, base = ev.tie == 1, ev.hit == 1, ev.base == 1
    print(
        f"{name}: 이동 블록(3) 차이 {lo:+.3f}~{hi:+.3f}, "
        f"맞은 것 중 공동 1위 {ties[hit].mean():.1%}, "
        f"공동 1위를 빼면 {(hit & ~ties).mean():.3f} (기준선 {(base & ~ties).mean():.3f})"
    )
