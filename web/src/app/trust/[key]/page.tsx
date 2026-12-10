import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { Loading, Section } from "@/components/section";
import { TrustBadge } from "@/components/trust-badge";
import { api, unwrap } from "@/lib/api/client";

export default function EvidencePage({ params }: PageProps<"/trust/[key]">) {
  return (
    <Suspense fallback={<Loading />}>
      <EvidenceCard params={params} />
    </Suspense>
  );
}

async function EvidenceCard({ params }: { params: PageProps<"/trust/[key]">["params"] }) {
  const { key } = await params;
  const result = await api.GET("/insights/{key}/evidence", { params: { path: { key } } });
  if (result.response.status === 404) notFound();
  const card = unwrap(result);

  return (
    <>
      <Link href="/trust" className="text-sm text-zinc-500 hover:underline">
        ← 신뢰도
      </Link>
      <h1 className="mt-2 mb-1 text-2xl font-bold">근거 카드: {card.name}</h1>
      <p className="mb-6">
        <TrustBadge label={card.label} />
      </p>

      <dl className="mb-8 divide-y divide-zinc-100 rounded-lg border border-zinc-200 bg-white">
        {card.rows.map((row) => (
          <div key={row.field} className="grid gap-1 px-5 py-3 sm:grid-cols-[10rem_1fr] sm:gap-4">
            <dt className="text-sm font-medium text-zinc-500">{row.field}</dt>
            <dd className="text-sm">{row.value}</dd>
          </div>
        ))}
      </dl>

      <Section title="언제 틀리나">
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {card.limits.map((limit) => (
            <li key={limit}>{limit}</li>
          ))}
        </ul>
      </Section>
      <p className="text-xs text-zinc-500">출처: {card.source}</p>
    </>
  );
}
