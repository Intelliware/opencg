import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AuditOutcomeBadge, AuditRecordView } from "@/components/AuditRecordView";
import { PageHeader } from "@/components/PageHeader";
import { getAudit } from "@/lib/api";

export const dynamic = "force-dynamic";

interface Props {
  params: Promise<{ id: string }>;
}

/** The record, or the not-found page. getAudit is cached, so the title and the page share one read. */
async function load(params: Props["params"]) {
  const { id } = await params;
  const numeric = Number(id);
  if (!Number.isFinite(numeric)) notFound();
  const record = await getAudit(numeric);
  if (!record) notFound();
  return record;
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const record = await load(params);
  return { title: `Audit #${record.id}` };
}

export default async function QueryDetailPage({ params }: Props) {
  const record = await load(params);
  const title = `Audit #${record.id}`;
  return (
    <>
      <PageHeader
        title={title}
        description={`${record.tool} · ${record.principal}`}
        breadcrumbs={[{ label: "Queries", href: "/queries" }, { label: title }]}
        actions={<AuditOutcomeBadge outcome={record.outcome} />}
      />
      <AuditRecordView record={record} />
    </>
  );
}
