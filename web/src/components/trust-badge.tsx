// 신뢰도 화면의 등급·감시 상태 (ADR-0025). 근거의 튼튼함은 이 어휘로만 말한다
const STYLES: Record<string, string> = {
  "검증된 예측": "bg-emerald-100 text-emerald-800",
  검증됨: "bg-emerald-100 text-emerald-800",
  통과: "bg-emerald-100 text-emerald-800",
  정상: "bg-emerald-100 text-emerald-800",
  "근거 약한 예측": "bg-amber-100 text-amber-800",
  "근거 약함": "bg-amber-100 text-amber-800",
  주의: "bg-amber-100 text-amber-800",
  "못 넘음": "bg-amber-100 text-amber-800",
  탈락: "bg-red-100 text-red-800",
  강등: "bg-red-100 text-red-800",
  "규칙 변경 확인 필요": "bg-red-100 text-red-800",
  사후: "bg-zinc-200 text-zinc-800",
  "사전 등록": "bg-sky-100 text-sky-800",
};

export function TrustBadge({ label }: { label: string | null | undefined }) {
  if (!label) return <span className="text-zinc-400">-</span>;
  const className = STYLES[label] ?? "bg-zinc-100 text-zinc-700";
  return <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${className}`}>{label}</span>;
}
