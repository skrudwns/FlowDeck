// API는 UTC로 주고, 화면은 한국 시간으로 보여준다 (ADR-0008, ADR-0009)
const kst = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const kstShort = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function formatKst(iso: string | null | undefined): string {
  return iso ? kst.format(new Date(iso)) : "-";
}

export function formatKstShort(iso: string): string {
  return kstShort.format(new Date(iso));
}

const SOURCE_LABELS: Record<string, string> = { danawa: "다나와", mockshop: "연습 쇼핑몰" };

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? source;
}

const won = new Intl.NumberFormat("ko-KR");

export function formatWon(value: number | null | undefined): string {
  return value == null ? "-" : `${won.format(value)}원`;
}

export function formatDuration(startIso: string, endIso: string | null): string {
  if (!endIso) return "진행 중";
  const seconds = Math.round((new Date(endIso).getTime() - new Date(startIso).getTime()) / 1000);
  return seconds >= 60 ? `${Math.floor(seconds / 60)}분 ${seconds % 60}초` : `${seconds}초`;
}

/** 비율(%)을 부호와 소수 한 자리로. 반올림해서 0이면 0%. */
export function formatPct(value: number | null | undefined): string {
  if (value == null) return "-";
  const rounded = Math.round(value * 10) / 10;
  if (rounded === 0) return "0%";
  return `${rounded > 0 ? "+" : ""}${rounded.toFixed(1)}%`;
}

/** 0~1 비율을 소수 한 자리 퍼센트로 (부호 없음). */
export function formatRate(value: number | null | undefined): string {
  return value == null ? "-" : `${(value * 100).toFixed(1)}%`;
}

/** 0~1 구간을 "83.1~86.1%"로. */
export function formatRange(range: readonly number[] | null | undefined): string {
  return range && range.length === 2 ? `${(range[0] * 100).toFixed(1)}~${(range[1] * 100).toFixed(1)}%` : "-";
}

/** 비율 차이를 "+10.0%p"로. */
export function formatPoints(value: number): string {
  const points = value * 100;
  return `${points >= 0 ? "+" : ""}${points.toFixed(1)}%p`;
}

/** 비율 차이 구간을 "+8.0~+11.9%p"로. */
export function formatPointsRange(range: readonly number[]): string {
  return range.length === 2 ? `${formatPoints(range[0]).slice(0, -2)}~${formatPoints(range[1])}` : "-";
}
