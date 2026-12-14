import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { EntityDetailView } from "./EntityDetailView";
import { PageHeader } from "@/components/PageHeader";
import { Badge } from "@/components/ui/badge";
import { getEntity } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";

export const dynamic = "force-dynamic";

interface Props {
  params: Promise<{ id: string }>;
}

/** The entity, or the not-found page. getEntity is cached, so the title and the page share one read. */
async function load(params: Props["params"]) {
  const { id } = await params;
  const entity = await getEntity(id);
  if (!entity) notFound();
  return entity;
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const entity = await load(params);
  return { title: entity.title ?? entity.source_uri };
}

export default async function EntityDetailPage({ params }: Props) {
  const entity = await load(params);
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canEditDescription = open || (session?.roles.includes("admin") ?? false);
  const title = entity.title ?? entity.source_uri;
  return (
    <>
      <PageHeader
        title={title}
        titleText={title}
        clampTitle
        description={`${entity.source} · ${entity.classification}`}
        breadcrumbs={[{ label: "Entities", href: "/entities" }, { label: title }]}
        actions={
          entity.tombstoned_at ? (
            // Rendered on the server only, so its local date is never re-rendered
            // in the browser's time zone (design D9b).
            <Badge variant="destructive">Tombstoned at {new Date(entity.tombstoned_at).toLocaleString()}</Badge>
          ) : null
        }
      />
      <EntityDetailView entity={entity} showTitle={false} canEditDescription={canEditDescription} />
    </>
  );
}
