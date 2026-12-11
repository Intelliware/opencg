import { notFound } from "next/navigation";
import { EntityDetailView } from "./EntityDetailView";
import { getEntity } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";

export const dynamic = "force-dynamic";

export default async function EntityDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const entity = await getEntity(id);
  if (!entity) notFound();
  // Edit is offered to admins only; the pipeline checks `entity.edit` again.
  // In `none` mode there is no session, and the pipeline's stub identity decides.
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canEditDescription = open || (session?.roles.includes("admin") ?? false);
  return <EntityDetailView entity={entity} canEditDescription={canEditDescription} />;
}
