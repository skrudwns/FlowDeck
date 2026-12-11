# %% [markdown]
# # AN-0014: 분석 시스템 타당성 점검에 쓴 수치
#
# 기록: docs/analysis/0014-validity-review.md
# 데이터: Neon 관측 테이블(읽기 전용).
# AN-0010 스크립트의 앞부분(자료 읽기, C1·C1b·E1 판정 표)을 그대로 돌린다.
#
# 1. 조사일별 적중률과 기준선과의 차이의 자기상관, 이동 블록 부트스트랩 구간 (블록 1·3·5 조사일)
# 2. 공동 1위를 맞음으로 치는 비중과, 틀림으로 칠 때의 적중률
# 3. 대장 p값에 Benjamini-Yekutieli(임의 의존에서도 FDR 보장)를 적용하면 몇 개가 남나

# %%
import os
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
os.chdir(HERE)

# AN-0010을 C4' 앞까지 돌리고, evaluate가 받는 판정 표를 가로챈다.
# E1 판정 행에는 다음 조사 최저가 공동 1위인지(tie)를 더한다
src = (HERE / "an0010.py").read_text()
head = src[: src.index("results.append(evaluate(\"C4'")]
row = 'rows.append({"d": d, "hit": int(bool(winners & best)), "base": int(bool(habit_set & best))})'
assert row in head
head = head.replace(row, row[:-2] + ', "tie": int(len(best) > 1)})')
signature = "def evaluate(name: str, ev: pd.DataFrame, threshold: float) -> dict:\n"
head = head.replace(signature, signature + "    CAPTURE[name] = ev.copy()\n")
ns: dict = {"__file__": str(HERE / "an0010.py"), "CAPTURE": {}}
exec(compile(head, "an0010_head", "exec"), ns)

# %% 1. 자기상관과 이동 블록 부트스트랩


def lag_corr(x: np.ndarray, k: int) -> float:
    return float(np.corrcoef(x[:-k], x[k:])[0, 1])


def moving_block(by, length: int, boot: int = 2000, seed: int = 0):
    rng = np.random.default_rng(seed)
    n = len(by)
    hit, judged, base = by.hit.values, by.n.values, by.base.values
    blocks = int(np.ceil(n / length))
    rates, diffs = [], []
    for _ in range(boot):
        starts = rng.integers(0, n - length + 1, blocks)
        idx = np.concatenate([np.arange(s, s + length) for s in starts])[:n]
        h, m, b = hit[idx].sum(), judged[idx].sum(), base[idx].sum()
        rates.append(h / m)
        diffs.append((h - b) / m)
    return np.percentile(rates, [2.5, 97.5]), np.percentile(diffs, [2.5, 97.5])


for name, ev in ns["CAPTURE"].items():
    if not name.startswith(("C1", "E1")):
        continue
    by = (
        ev.groupby("d")
        .agg(hit=("hit", "sum"), base=("base", "sum"), n=("hit", "size"))
        .sort_index()
    )
    rate = (by.hit / by.n).values
    diff = ((by.hit - by.base) / by.n).values
    print(
        f"{name}: 조사일 {len(by)}, "
        f"적중률 자기상관 lag1 {lag_corr(rate, 1):+.2f} lag2 {lag_corr(rate, 2):+.2f}, "
        f"차이 자기상관 lag1 {lag_corr(diff, 1):+.2f}"
    )
    for length in (1, 3, 5):
        (lo, hi), (dlo, dhi) = moving_block(by, length)
        print(f"   블록 {length}: 구간 {lo:.3f}~{hi:.3f}, 차이 {dlo:+.3f}~{dhi:+.3f}")

# %% 2. 공동 1위

next_min, habit = ns["next_min"], ns["habit"]
for label, named, judge in (
    ("C1", ns["now_min"], ns["judge"]),
    ("C1b", ns["named_b"], ns["judge_b"]),
):
    ties = next_min[judge].sum(axis=1) > 1
    hit = (named & next_min)[judge].any(axis=1)
    base = (habit & next_min)[judge].any(axis=1)
    print(
        f"{label}: 판정 {int(judge.sum()):,}건, 다음 조사 최저가가 공동 1위 {ties.mean():.1%}, "
        f"맞은 것 중 공동 1위 {ties[hit].mean():.1%}"
    )
    print(
        f"   공동 1위를 틀림으로 치면 {(hit & ~ties).mean():.3f} (원래 {hit.mean():.3f}), "
        f"기준선 {(base & ~ties).mean():.3f} (원래 {base.mean():.3f})"
    )

e1 = ns["CAPTURE"]["E1 분류별 단위가격 최저"]
ties, hit, base = e1.tie == 1, e1.hit == 1, e1.base == 1
print(
    f"E1: 판정 {len(e1):,}건, 다음 조사 최저가가 공동 1위 {ties.mean():.1%}, "
    f"맞은 것 중 공동 1위 {ties[hit].mean():.1%}"
)
print(
    f"   공동 1위를 틀림으로 치면 {(hit & ~ties).mean():.3f} (원래 {hit.mean():.3f}), "
    f"기준선 {(base & ~ties).mean():.3f} (원래 {base.mean():.3f})"
)

# %% 3. Benjamini-Yekutieli

from flowdeck.trust.ledger import FDR_Q, benjamini_hochberg, find_root, load_ledger  # noqa: E402

family = {
    s.id: s.p_value for n in load_ledger(find_root()) for s in n.signals if s.p_value is not None
}
m = len(family)
harmonic = sum(1 / i for i in range(1, m + 1))
bh = benjamini_hochberg(family, FDR_Q)
by_ = benjamini_hochberg(family, FDR_Q / harmonic)
print(
    f"묶음 {m}개: BH(q={FDR_Q}) 통과 {len(bh)}, "
    f"BY(q={FDR_Q}/{harmonic:.3f}={FDR_Q / harmonic:.4f}) 통과 {len(by_)}"
)
only_bh, neither = sorted(bh - by_), sorted(set(family) - bh)
print(f"   BH만 통과: {only_bh}, 둘 다 못 넘음: {neither}")
