import type { ConceptKind } from "@opencg/shared";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache, Suspense } from "react";

import { CandidateAliasRow } from "@/components/CandidateAliasRow";
import { KindBadge } from "@/components/KindBadge";
import { OntologyConceptRow } from "@/components/OntologyConceptRow";
import { PageHeader } from "@/components/PageHeader";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { getKind, listConceptsByKind, listKinds } from "@/lib/api";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { ConceptPanelProvider } from "@/lib/concept-panel";
import { kindTrail, originLabel, stateLabel } from "@/lib/ontology";
import { PAGES } from "@/lib/pages";
import { OntologyConceptPanel } from "../../OntologyConceptPanel";
import { LineageSection, LineageSkeleton } from "../../sections";

export const dynamic = "force-dynamic";

const PAGE_SIZE = 50;

interface Props {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ offset?: string }>;
}

const load = cache(async (id: string) => {
  const read = await getKind(id);
  if (read.status === "missing") notFound();
  return read;
});

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { id } = await params;
  const read = await load(id);
  return { title: read.status === "ok" ? read.data.name : PAGES.kinds.title };
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="rounded-lg border p-4">
      <h2 id={id} className="mb-2 text-base font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

export default async function KindPage({ params, searchParams }: Props) {
  const { id } = await params;
  const offset = Math.max(Number((await searchParams).offset) || 0, 0);
  const read = await load(id);
  if (read.status === "policy_unavailable") {
    return (
      <>
        <PageHeader {...PAGES.kinds} breadcrumbs={[{ label: "Ontology", href: "/ontology" }, { label: "Kind" }]} />
        <PolicyUnavailable />
      </>
    );
  }
  const kind: ConceptKind = read.data;
  const [kindsRead, conceptsRead] = await Promise.all([listKinds("confirmed,candidate"), listConceptsByKind({ kindId: id, limit: PAGE_SIZE, offset })]);
  if (kindsRead.status === "policy_unavailable" || conceptsRead.status === "policy_unavailable") {
    return (
      <>
        <PageHeader title={kind.name} breadcrumbs={[{ label: "Ontology", href: "/ontology" }, { label: kind.name }]} />
        <PolicyUnavailable />
      </>
    );
  }
  const kinds = kindsRead.status === "ok" ? kindsRead.data.items : [];
  // A hidden parent leaves the trail at this kind, so it reads as top-level (design D5).
  const trail = kindTrail([...kinds.filter((k) => k.kind_id !== id), kind], id);
  const children = kinds.filter((k) => k.parent_kind_id === id && k.kind_id !== id);
  const concepts = conceptsRead.status === "ok" ? conceptsRead.data : { items: [], total: 0, has_more: false };
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  const canWrite = open || (session?.roles.includes("admin") ?? false);
  // Present only for callers with graph.write: the section follows the field, not the role.
  const candidateAliases = Array.isArray(kind.candidate_aliases) ? kind.candidate_aliases : null;
  const href = (n: number) => (n ? `/ontology/kinds/${encodeURIComponent(id)}?offset=${n}` : `/ontology/kinds/${encodeURIComponent(id)}`);

  return (
    <ConceptPanelProvider>
      <PageHeader
        title={kind.name}
        titleText={kind.name}
        clampTitle
        description={`${stateLabel(kind.state)} · ${originLabel(kind.origin)}`}
        breadcrumbs={[
          { label: "Ontology", href: "/ontology" },
          ...trail.slice(0, -1).map((k) => ({ label: k.name, href: `/ontology?kind=${encodeURIComponent(k.kind_id)}` })),
          { label: kind.name },
        ]}
      />
      <div className="space-y-4">
        <Section id="kind-definition" title="Definition">
          {kind.definition ? <p className="whitespace-pre-wrap break-words text-sm">{kind.definition}</p> : <p className="text-sm text-fg-muted">No definition to show</p>}
          <p className="mt-2 break-words text-sm">
            <span className="text-fg-muted">Aliases: </span>
            {kind.aliases.length ? kind.aliases.join(", ") : "No aliases to show"}
          </p>
        </Section>
        {candidateAliases ? (
          <Section id="kind-candidate-aliases" title="Candidate aliases">
            {candidateAliases.length ? (
              <div className="divide-y">
                {candidateAliases.map((alias) => <CandidateAliasRow key={alias.label_id} alias={alias} />)}
              </div>
            ) : (
              <p className="text-sm text-fg-muted">No candidate aliases to show</p>
            )}
          </Section>
        ) : null}
        <Section id="kind-narrower" title="Narrower kinds">
          {children.length ? (
            <ul className="space-y-1 text-sm">
              {children.map((child) => (
                <li key={child.kind_id}>
                  <Link href={`/ontology/kinds/${encodeURIComponent(child.kind_id)}`}>
                    <KindBadge kind={child} />
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted">No narrower kinds to show</p>
          )}
        </Section>
        <Section id="kind-concepts" title="Concepts of this kind">
          {concepts.items.length ? (
            <div className="rounded-md border border-b-0">
              {concepts.items.map((c) => <OntologyConceptRow key={c.concept_id} concept={c} />)}
            </div>
          ) : (
            <p className="text-sm text-fg-muted">No concepts to show for this kind</p>
          )}
          {offset > 0 || concepts.has_more ? (
            <nav aria-label="Pages" className="mt-3 flex justify-between text-sm">
              {offset > 0 ? <Link href={href(Math.max(offset - PAGE_SIZE, 0))}>‹ Previous page</Link> : <span />}
              {concepts.has_more ? <Link href={href(offset + PAGE_SIZE)}>Next page ›</Link> : null}
            </nav>
          ) : null}
        </Section>
        <Section id="kind-lineage" title="Lineage">
          <Suspense fallback={<LineageSkeleton />}>
            <LineageSection targetKind="kind" id={id} />
          </Suspense>
        </Section>
      </div>
      <OntologyConceptPanel canWrite={canWrite} kinds={kinds} />
    </ConceptPanelProvider>
  );
}
