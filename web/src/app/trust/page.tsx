import Link from "next/link";
import { Suspense } from "react";

import { Loading, Section } from "@/components/section";
import { TrustBadge } from "@/components/trust-badge";
import { api, unwrap, type Trust } from "@/lib/api/client";
import { formatKst, formatPoints, formatPointsRange, formatRange, formatRate } from "@/lib/format";

const TH = "px-4 py-2";
const TD = "px-4 py-2 align-top";

export default function TrustPage() {
  return (
    <>
      <h1 className="mb-2 text-2xl font-bold">신뢰도</h1>
      <p className="mb-6 text-sm text-zinc-500">
        인사이트마다 얼마나 맞았는지, 무엇보다 나은지, 규칙을 결과보다 먼저 정했는지, 실제로 내보낸 뒤에는 어땠는지를
        모았다. 떨어진 신호도 지우지 않는다.
      </p>
      <Suspense fallback={<Loading />}>
        <TrustBody />
      </Suspense>
    </>
  );
}

async function TrustBody() {
  const trust = unwrap(await api.GET("/trust"));
  const tested = Object.entries(trust.totals)
    .filter(([, n]) => n > 0)
    .map(([grade, n]) => `${grade} ${n}`)
    .join(", ");

  return (
    <>
      <Section title="인사이트">
        <Table head={["인사이트", "종류", "되짚어 본 적중률 (95% 구간)", "단순 규칙", "실제 성적 감시"]}>
          {trust.insights.map((i) => (
            <tr key={i.key} className="border-b border-zinc-100 last:border-0">
              <td className={TD}>
                <Link href={`/trust/${i.key}`} className="font-medium hover:underline">
                  {i.name}
                </Link>
                <p className="text-xs text-zinc-500">{i.question}</p>
              </td>
              <td className={TD}>
                <TrustBadge label={i.label} />
              </td>
              <td className={TD}>
                {i.label === "관측" || i.rate == null
                  ? "-"
                  : `${formatRate(i.rate)}${i.low != null && i.high != null ? ` (${formatRange([i.low, i.high])})` : ""}`}
              </td>
              <td className={TD}>{i.label === "관측" ? "-" : formatRate(i.baseline)}</td>
              <td className={TD}>
                <TrustBadge label={i.monitor} />
              </td>
            </tr>
          ))}
        </Table>
      </Section>

      <Section title="실제로 내보낸 카드의 성적">
        <Table head={["카드", "채점한 브리프", "맞음", "실제 적중률", "말한 적중률", "감시 (95% 신뢰 수열)", "단순 규칙과 차이", "Brier"]}>
          {trust.live.map((r) => (
            <LiveRow key={r.kind} r={r} />
          ))}
        </Table>
        <p className="mt-2 text-xs text-zinc-500">
          조사일마다 적중률을 하나로 보고 신뢰 수열을 낸다. 몇 번을 들여다봐도 잘못 울릴 확률이 5%를 넘지 않는다. 상한이
          되짚어 본 적중률보다 낮으면 주의, 단순 규칙보다 낮으면 자동 강등한다. 되돌리는 것은 사람이 한다.
        </p>
      </Section>

      <Section title="시험한 모든 신호">
        <p className="mb-3 text-sm text-zinc-600">
          신호 {trust.signals.length}개: {tested}. 다중 검정(Benjamini-Hochberg, q = {trust.fdr_q.toFixed(2)}): p값이 있는
          신호 {trust.fdr_family}개 중 {trust.fdr_passed}개 통과.
        </p>
        <Table head={["신호", "등급", "맞은 비율", "구간", "기준", "기준선", "p값", "다중 검정", "판정 수", "분석"]}>
          {trust.signals.map((s) => (
            <tr key={s.id} className="border-b border-zinc-100 last:border-0">
              <td className={TD}>
                <span className="font-mono text-xs text-zinc-500">{s.id}</span>
                <p>{s.name}</p>
              </td>
              <td className={TD}>
                <TrustBadge label={s.grade} />
              </td>
              <td className={TD}>{s.rate}</td>
              <td className={TD}>{s.interval}</td>
              <td className={TD}>{s.threshold}</td>
              <td className={TD}>{s.baseline}</td>
              <td className={TD}>{s.p}</td>
              <td className={TD}>
                <TrustBadge label={s.multiple_testing} />
              </td>
              <td className={TD}>
                {s.judged} <span className="text-xs text-zinc-500">({s.units})</span>
              </td>
              <td className={TD}>
                <TrustBadge label={s.analysis_status} />
              </td>
            </tr>
          ))}
        </Table>
      </Section>

      <Section title="사전 등록 대장">
        <p className="mb-3 text-sm text-zinc-600">
          규칙 커밋이 결과 커밋보다 앞서면 사전 등록, 같은 커밋이면 사후다. 커밋은 저장소에서 누구나 확인할 수 있다.
        </p>
        <Table head={["분석", "제목", "규칙 커밋", "결과 커밋", "상태", "표시"]}>
          {trust.analyses.map((a) => (
            <tr key={a.analysis} className="border-b border-zinc-100 last:border-0">
              <td className={`${TD} font-mono text-xs`}>{a.analysis}</td>
              <td className={TD}>{a.title}</td>
              <td className={`${TD} font-mono text-xs`}>
                {a.rules_commit ?? "-"} <span className="text-zinc-500">{a.rules_day}</span>
              </td>
              <td className={`${TD} font-mono text-xs`}>
                {a.results_commit ?? "-"} <span className="text-zinc-500">{a.results_day}</span>
              </td>
              <td className={TD}>
                <TrustBadge label={a.status} />
              </td>
              <td className={`${TD} text-xs text-zinc-600`}>{a.marks.join("; ") || "-"}</td>
            </tr>
          ))}
        </Table>
      </Section>

      <Section title="바뀐 기록">
        {trust.changes.length === 0 ? (
          <p className="text-sm text-zinc-500">아직 없다.</p>
        ) : (
          <Table head={["언제", "인사이트", "무엇이", "바뀜", "이유"]}>
            {trust.changes.map((c, idx) => (
              <tr key={idx} className="border-b border-zinc-100 last:border-0">
                <td className={TD}>{formatKst(c.changed_at)}</td>
                <td className={TD}>{c.insight}</td>
                <td className={TD}>{c.field}</td>
                <td className={TD}>
                  {c.old ?? "-"} → {c.new}
                </td>
                <td className={TD}>
                  {c.reason}
                  {c.link ? <span className="text-xs text-zinc-500"> ({c.link})</span> : null}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Section>
    </>
  );
}

function LiveRow({ r }: { r: Trust["live"][number] }) {
  const actual =
    r.judged === 0
      ? "-"
      : r.interval
        ? `${formatRate(r.rate)} (${formatRange(r.interval)})`
        : `${formatRate(r.rate)} (조사일 10개 전, 아직 판단 이름)`;
  return (
    <tr className="border-b border-zinc-100 last:border-0">
      <td className={TD}>{r.name}</td>
      <td className={TD}>{r.briefs}회</td>
      <td className={TD}>{r.judged ? `${r.hits}/${r.judged}` : "-"}</td>
      <td className={TD}>{actual}</td>
      <td className={TD}>{formatRate(r.stated_rate ?? r.backtest)}</td>
      <td className={TD}>
        <TrustBadge label={r.status} />
        {r.sequence ? <span className="ml-1 text-xs text-zinc-500">{formatRange(r.sequence)}</span> : null}
        {r.reason ? <p className="text-xs text-zinc-500">{r.reason}</p> : null}
      </td>
      <td className={TD}>
        {r.paired_diff == null || r.baseline_live == null ? (
          "-"
        ) : (
          <>
            {formatPoints(r.paired_diff)}
            <p className="text-xs text-zinc-500">
              단순 규칙 {formatRate(r.baseline_live)}, 짝 {r.paired}건
              {r.paired_interval ? `, 95% 구간 ${formatPointsRange(r.paired_interval)}` : ", 조사일 10개 전"}
            </p>
          </>
        )}
      </td>
      <td className={TD}>
        {r.brier == null ? (
          "-"
        ) : (
          <>
            {r.brier.toFixed(3)}
            <p className="text-xs text-zinc-500">
              단순 규칙 {r.brier_baseline?.toFixed(3)}, 기술 점수 {r.skill?.toFixed(2)}
            </p>
          </>
        )}
      </td>
    </tr>
  );
}

function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-zinc-200 bg-white">
      <table className="w-full text-sm">
        <thead className="border-b border-zinc-200 bg-zinc-50 text-left text-xs text-zinc-500">
          <tr>
            {head.map((h) => (
              <th key={h} className={TH}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
