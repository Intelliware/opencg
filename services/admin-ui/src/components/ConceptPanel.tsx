"use client";

// Layout after Tailwind Plus's "Application UI > Overlays > Drawers > File
// details example", built on the Radix sheet (focus trap, Esc, focus return).

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, MoreHorizontal, X } from "lucide-react";
import type { ConceptCommunityResponse, ConceptDetail, ConceptKind, Entity, UnderstandingRatingResponse } from "@opencg/shared";
import { CommunitySection } from "@/components/CommunitySection";
import { ConceptPicker } from "@/components/ConceptPicker";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { DescriptionEditor } from "@/components/DescriptionEditor";
import { NeighbourRow } from "@/components/NeighbourRow";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { QualityBadge } from "@/components/QualityBadge";
import { UnderstandingCard } from "@/components/UnderstandingCard";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { adminWrite } from "@/lib/admin-write";
import { useConceptPanel } from "@/lib/concept-panel";
import { CONCEPT_PAGE } from "@/lib/nav";
import { kindTrail } from "@/lib/ontology";
import { isPolicyUnavailable } from "@/lib/policy";
import { checkProxyAuth } from "@/lib/proxy-client";
import { cn } from "@/lib/utils";

/** Source documents read for their description, quality and understanding. */
export const MAX_DOCUMENTS = 5;

export type ConceptLoad =
  | { status: "loading" }
  | { status: "ready"; concept: ConceptDetail }
  | { status: "missing" }
  | { status: "policy" }
  | { status: "error" };

export type DocumentsLoad =
  | { status: "loading" }
  | { status: "ready"; documents: Entity[]; more: number };

// --- data ------------------------------------------------------------------

async function readConcept(conceptId: string): Promise<ConceptLoad> {
  const res = await fetch(`/api/proxy/graph/concepts/${encodeURIComponent(conceptId)}`, { cache: "no-store" });
  const auth = await checkProxyAuth(res, "view this concept");
  if (auth.kind !== "ok") return { status: "error" };
  if (res.status === 404) return { status: "missing" };
  if (await isPolicyUnavailable(res)) return { status: "policy" };
  if (!res.ok) return { status: "error" };
  return { status: "ready", concept: (await res.json()) as ConceptDetail };
}

/** The concept's source documents, most recent first, one each. */
export function documentIds(concept: ConceptDetail): string[] {
  return [...new Set((concept.sources ?? []).map((s) => s.document_id))];
}

async function readDocuments(concept: ConceptDetail): Promise<DocumentsLoad> {
  const ids = documentIds(concept);
  const reads = await Promise.all(
    ids.slice(0, MAX_DOCUMENTS).map(async (id) => {
      const res = await fetch(`/api/proxy/entities/${encodeURIComponent(id)}`, { cache: "no-store" }).catch(() => null);
      // A document the viewer may not read is left out, as if it didn't exist.
      return res?.ok ? ((await res.json()) as Entity) : null;
    }),
  );
  return {
    status: "ready",
    documents: reads.filter((e): e is Entity => e !== null),
    more: Math.max(ids.length - MAX_DOCUMENTS, 0),
  };
}

function useConceptLoad(conceptId: string | null, reload: number): ConceptLoad {
  const [load, setLoad] = useState<ConceptLoad>({ status: "loading" });
  useEffect(() => {
    if (!conceptId) return;
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- shows the skeleton for the read this effect starts
    setLoad((prev) => (prev.status === "ready" && prev.concept.concept_id === conceptId ? prev : { status: "loading" }));
    readConcept(conceptId)
      .catch((): ConceptLoad => ({ status: "error" }))
      .then((next) => active && setLoad(next));
    return () => {
      active = false;
    };
  }, [conceptId, reload]);
  return load;
}

function useDocumentsLoad(concept: ConceptDetail | null, reload: number): DocumentsLoad {
  const [load, setLoad] = useState<DocumentsLoad>({ status: "loading" });
  const key = concept ? `${concept.concept_id}|${documentIds(concept).join(",")}` : "";
  useEffect(() => {
    if (!concept) return;
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- shows the placeholder for the reads this effect starts
    setLoad({ status: "loading" });
    readDocuments(concept).then((next) => active && setLoad(next));
    return () => {
      active = false;
    };
    // `key` stands for the concept's identity and sources.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, reload]);
  return load;
}

// --- writes ----------------------------------------------------------------

async function writeConcept(path: string, method: string, body: object, action: string, success: string) {
  const result = await adminWrite(
    `/api/proxy/graph/${path}`,
    { method, headers: { "content-type": "application/json" }, body: JSON.stringify(body) },
    { action, success },
  );
  return result.ok;
}

async function saveDocumentDescription(entityId: string, text: string | null): Promise<string | null> {
  const res = await fetch(`/api/proxy/entities/${encodeURIComponent(entityId)}`, {
    method: "PATCH",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ description: text }),
  });
  const auth = await checkProxyAuth(res, "edit this entity's description");
  if (auth.kind === "signin") return null;
  if (auth.kind === "denied") return auth.message;
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as { detail?: { message?: string } | string };
    const message = typeof body.detail === "string" ? body.detail : body.detail?.message;
    return `Save failed (${res.status})${message ? `: ${message}` : ""}`;
  }
  return null;
}

async function rateDocument(
  entityId: string,
  score: number,
  comment: string | null,
): Promise<UnderstandingRatingResponse | string> {
  const res = await fetch(`/api/proxy/entities/${encodeURIComponent(entityId)}/understanding/rating`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(comment ? { score, comment } : { score }),
  });
  const auth = await checkProxyAuth(res, "rate this document's understanding");
  if (auth.kind === "signin") return "Signing in…";
  if (auth.kind === "denied") return auth.message;
  if (!res.ok) return `Save failed (${res.status})`;
  return (await res.json()) as UnderstandingRatingResponse;
}

// --- view ------------------------------------------------------------------

const STATE_BADGE: Record<string, string> = {
  confirmed: "bg-success-subtle text-success-fg",
  candidate: "bg-warning-subtle text-warning-fg",
  tombstoned: "bg-danger-subtle text-danger-fg",
};

function StateBadge({ state }: { state: string }) {
  return (
    <span className={cn("inline-flex rounded-md px-2 py-0.5 text-xs font-medium", STATE_BADGE[state] ?? "bg-muted")}>
      {state}
    </span>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title}>
      <h3 className="text-sm font-medium text-fg">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function kindLabel(trail: readonly ConceptKind[]): string {
  return trail.length ? trail.map((k) => k.name).join(" › ") : "No kind";
}

function Facts({ rows }: { rows: Array<[string, React.ReactNode]> }) {
  return (
    <dl className="divide-y border-y">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 py-2.5 text-sm">
          <dt className="shrink-0 text-fg-muted">{label}</dt>
          <dd className="min-w-0 break-words text-right text-fg">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function SourceDocuments({
  load,
  canWrite,
  onChanged,
}: {
  load: DocumentsLoad;
  canWrite: boolean;
  onChanged: () => void;
}) {
  if (load.status === "loading") {
    return (
      <div className="space-y-2" aria-busy>
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-4 w-1/2" />
      </div>
    );
  }
  if (!load.documents.length) return <p className="text-sm text-fg-muted">No source documents you can read.</p>;
  const [first, ...rest] = load.documents;
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <DocumentTitle entity={first} />
        <DescriptionEditor
          key={`${first.entity_id}|${first.description ?? ""}`}
          description={first.description}
          derived={metaString(first, "description_derived")}
          source={metaString(first, "description_source")}
          editedBy={metaString(first, "description_edited_by")}
          editedAt={metaString(first, "description_edited_at")}
          canEdit={canWrite}
          onSave={async (text) => {
            const problem = await saveDocumentDescription(first.entity_id, text);
            if (!problem) onChanged();
            return problem;
          }}
        />
        {first.understanding || first.understanding_meta ? (
          <UnderstandingCard
            key={first.understanding_meta?.generated_at ?? first.understanding ?? "none"}
            understanding={first.understanding}
            meta={first.understanding_meta}
            qualityScore={first.quality_score}
            ratingCount={first.quality_rating_count}
            myRating={first.my_rating}
            onRate={(score, comment) => rateDocument(first.entity_id, score, comment)}
          />
        ) : null}
      </div>
      {rest.length ? (
        <ul className="divide-y border-y">
          {rest.map((entity) => (
            <li key={entity.entity_id} className="space-y-1 py-2.5">
              <DocumentTitle entity={entity} />
              {entity.description ? <p className="text-sm text-fg-muted">{entity.description}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {load.more ? (
        <p className="text-xs text-fg-muted">
          and {load.more} more source document{load.more === 1 ? "" : "s"}
        </p>
      ) : null}
    </div>
  );
}

function metaString(entity: Entity, key: string): string | null {
  const value = entity.metadata?.[key];
  return typeof value === "string" ? value : null;
}

function DocumentTitle({ entity }: { entity: Entity }) {
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm">
      <a href={`/entities/${entity.entity_id}`} className="font-medium text-primary underline-offset-4 hover:underline">
        {entity.title || entity.source_uri}
      </a>
      {entity.quality_score != null ? (
        <QualityBadge score={entity.quality_score} count={entity.quality_rating_count} />
      ) : null}
    </p>
  );
}

function Relationships({
  concept,
  onNavigate,
}: {
  concept: ConceptDetail;
  onNavigate: (conceptId: string) => void;
}) {
  const confirmed = concept.neighbours_confirmed;
  const candidate = concept.neighbours_candidate;
  const list = (items: typeof confirmed, empty: string) =>
    items.length ? (
      <ul className="divide-y">
        {items.map((n) => (
          <NeighbourRow
            key={n.edge.edge_id}
            neighbour={n}
            conceptId={concept.concept_id}
            conceptName={concept.name}
            onNavigate={onNavigate}
          />
        ))}
      </ul>
    ) : (
      <p className="py-3 text-sm text-fg-muted">{empty}</p>
    );
  return (
    <Tabs defaultValue={confirmed.length || !candidate.length ? "confirmed" : "candidate"}>
      <TabsList className="grid w-full grid-cols-2">
        <TabsTrigger value="confirmed">Confirmed {confirmed.length}</TabsTrigger>
        <TabsTrigger value="candidate">Candidate {candidate.length}</TabsTrigger>
      </TabsList>
      <TabsContent value="confirmed">{list(confirmed, "No confirmed relationships.")}</TabsContent>
      <TabsContent value="candidate">{list(candidate, "No candidate relationships.")}</TabsContent>
    </Tabs>
  );
}

function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

function EditForm({
  concept,
  formId,
  onSubmit,
}: {
  concept: ConceptDetail;
  formId: string;
  onSubmit: (changes: { name: string; description: string | null; aliases: string[] }) => void;
}) {
  const [name, setName] = useState(concept.name);
  const [description, setDescription] = useState(concept.description ?? "");
  const [aliases, setAliases] = useState(concept.aliases.join(", "));
  return (
    <form
      id={formId}
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!name.trim()) return;
        onSubmit({
          name: name.trim(),
          description: description.trim() || null,
          aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean),
        });
      }}
    >
      <p className="rounded-md bg-info-subtle px-3 py-2 text-xs text-info-fg">
        Everyone who can see this concept will see your changes.
      </p>
      <label className="block space-y-1 text-sm">
        <span className="font-medium">Name</span>
        <Input value={name} onChange={(e) => setName(e.target.value)} required />
      </label>
      <label className="block space-y-1 text-sm">
        <span className="font-medium">Description</span>
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={4}
          className="w-full rounded-md border bg-transparent px-3 py-2 text-sm shadow-1 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
        />
      </label>
      <label className="block space-y-1 text-sm">
        <span className="font-medium">Aliases</span>
        <Input value={aliases} onChange={(e) => setAliases(e.target.value)} />
        <span className="text-xs text-fg-muted">Separate aliases with commas.</span>
      </label>
    </form>
  );
}

export interface ConceptPanelViewProps {
  open: boolean;
  onClose: () => void;
  load: ConceptLoad;
  documents: DocumentsLoad;
  canWrite: boolean;
  canGoBack: boolean;
  onBack: () => void;
  /** Show another concept in the panel (a relationship's name). */
  onNavigate: (conceptId: string) => void;
  onRetry: () => void;
  /** After a write that leaves the concept in place. */
  onChanged: () => void;
  /** After a tombstone: the concept is gone, so the panel closes. */
  onTombstoned: () => void;
  /** Absent where the map is already behind the panel. */
  onOpenInMap?: (conceptId: string) => void;
  /** The element focus returns to on close. */
  returnFocus?: () => HTMLElement | null;
  /** The community summary, when the community read returned one. */
  communitySummary?: string | null;
  /** Show the concept's whole community on the map. */
  onShowCommunity?: (conceptId: string) => void;
  /** Start in the editing state (stories). */
  initialEditing?: boolean;
  /**
   * The visible kinds, on the ontology screens: the panel then shows the
   * concept's kind and its trail ("No kind" when unkinded or the kind is hidden).
   */
  kinds?: readonly ConceptKind[];
}

/** The concept panel's markup for a given load state; ConceptPanel feeds it. */
export function ConceptPanelView({
  open,
  onClose,
  load,
  documents,
  canWrite,
  canGoBack,
  onBack,
  onNavigate,
  onRetry,
  onChanged,
  onTombstoned,
  onOpenInMap,
  returnFocus,
  communitySummary,
  onShowCommunity,
  initialEditing = false,
  kinds,
}: ConceptPanelViewProps) {
  const [editing, setEditing] = useState(initialEditing);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [merging, setMerging] = useState(false);
  const concept = load.status === "ready" ? load.concept : null;
  const conceptId = concept?.concept_id;
  const [editingFor, setEditingFor] = useState(conceptId);

  // A different concept leaves the editing state (state adjusted during render).
  if (conceptId !== editingFor) {
    setEditingFor(conceptId);
    setEditing(false);
  }

  async function run(write: () => Promise<boolean>, after: () => void) {
    setBusy(true);
    try {
      if (await write()) after();
    } finally {
      setBusy(false);
    }
  }

  const transition = (action: "promote" | "demote") =>
    concept &&
    run(
      () =>
        writeConcept(
          `concepts/${concept.concept_id}/${action}`,
          "POST",
          { reason: "admin review" },
          `${action} this concept`,
          action === "promote" ? "Concept promoted" : "Concept demoted",
        ),
      onChanged,
    );

  const formId = "concept-panel-edit";
  const all = concept ? [...concept.neighbours_confirmed, ...concept.neighbours_candidate] : [];
  const outgoing = all.filter((n) => n.edge.from_concept_id === conceptId).length;

  return (
    <Sheet open={open} onOpenChange={(next) => !next && onClose()}>
      <SheetContent
        side="right"
        hideClose
        aria-describedby={undefined}
        overlayClassName="bg-surface-overlay/60 md:bg-transparent"
        className="flex w-full max-w-full flex-col gap-0 bg-surface-panel p-0 shadow-3 sm:max-w-full md:max-w-md"
        onCloseAutoFocus={(event) => {
          const opener = returnFocus?.();
          if (opener?.isConnected) {
            event.preventDefault();
            opener.focus();
          }
        }}
      >
        <header className="flex items-start gap-2 border-b px-5 py-4">
          {canGoBack ? (
            <Button variant="ghost" size="icon" className="-ml-2 h-8 w-8 shrink-0" onClick={onBack}>
              <ArrowLeft className="h-4 w-4" aria-hidden />
              <span className="sr-only">Back to the previous concept</span>
            </Button>
          ) : null}
          <div className="min-w-0 flex-1">
            {load.status === "loading" ? (
              <>
                <SheetTitle className="sr-only">Loading concept</SheetTitle>
                <Skeleton className="h-6 w-3/4" />
              </>
            ) : concept ? (
              <>
                <SheetTitle className="line-clamp-2 break-words text-base font-semibold text-fg">
                  {concept.name}
                </SheetTitle>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-fg-muted">
                  <StateBadge state={concept.state} />
                  {concept.symbol_kind ? <span>{concept.symbol_kind}</span> : null}
                </div>
              </>
            ) : (
              <SheetTitle className="text-base font-semibold text-fg">
                {load.status === "missing"
                  ? "Concept not available"
                  : load.status === "policy"
                    ? "The access policy is unavailable"
                    : "Couldn't load this concept"}
              </SheetTitle>
            )}
          </div>
          <SheetClose asChild>
            <Button variant="ghost" size="icon" className="-mr-2 h-8 w-8 shrink-0">
              <X className="h-4 w-4" aria-hidden />
              <span className="sr-only">Close panel</span>
            </Button>
          </SheetClose>
        </header>

        <div className="flex-1 space-y-6 overflow-y-auto px-5 py-5">
          {load.status === "loading" ? (
            <div className="space-y-4" aria-busy>
              <SheetDescription className="sr-only">Loading the concept&apos;s details.</SheetDescription>
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-32 w-full" />
            </div>
          ) : load.status === "missing" ? (
            <p className="text-sm text-fg-muted">
              This concept doesn&apos;t exist, or you don&apos;t have access to it.
            </p>
          ) : load.status === "policy" ? (
            <div className="space-y-3">
              <PolicyUnavailable />
              <Button variant="outline" onClick={onRetry}>
                Retry
              </Button>
            </div>
          ) : load.status === "error" ? (
            <div className="space-y-3">
              <p className="text-sm text-fg-muted">Something went wrong reading this concept.</p>
              <Button variant="outline" onClick={onRetry}>
                Retry
              </Button>
            </div>
          ) : editing && concept ? (
            <EditForm
              key={concept.concept_id}
              concept={concept}
              formId={formId}
              onSubmit={(changes) =>
                void run(
                  () =>
                    writeConcept(
                      `concepts/${concept.concept_id}`,
                      "PATCH",
                      { ...changes, reason: "admin edit" },
                      "edit this concept",
                      "Concept saved",
                    ),
                  () => {
                    setEditing(false);
                    onChanged();
                  },
                )
              }
            />
          ) : concept ? (
            <>
              <Section title="Description">
                <p className={cn("text-sm", concept.description ? "text-fg" : "italic text-fg-muted")}>
                  {concept.description || "No description."}
                </p>
              </Section>
              <Section title="Information">
                <Facts
                  rows={[
                    ["Aliases", concept.aliases.length ? concept.aliases.join(", ") : "None"],
                    ...(kinds ? [["Kind", kindLabel(kindTrail(kinds, concept.kind_id))] as [string, string]] : []),
                    ["Relationships", `${all.length - outgoing} in · ${outgoing} out`],
                    ...(concept.extractor_version ? [["Extractor", concept.extractor_version] as [string, string]] : []),
                    ["Added", day(concept.created_at)],
                  ]}
                />
              </Section>
              {concept.community !== undefined ? (
                <CommunitySection
                  community={concept.community}
                  summary={communitySummary}
                  onShow={
                    concept.community && onShowCommunity ? () => onShowCommunity(concept.concept_id) : undefined
                  }
                />
              ) : null}
              <Section title="Source documents">
                <SourceDocuments load={documents} canWrite={canWrite} onChanged={onChanged} />
              </Section>
              <Section title="Relationships">
                <Relationships concept={concept} onNavigate={onNavigate} />
              </Section>
            </>
          ) : null}
        </div>

        {concept ? (
          <footer className="flex flex-wrap items-center gap-2 border-t bg-surface-panel px-5 py-3">
            {editing ? (
              <>
                <Button type="submit" form={formId} disabled={busy}>
                  Save
                </Button>
                <Button variant="outline" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
              </>
            ) : (
              <>
                {canWrite ? (
                  <>
                    <Button size="sm" disabled={busy || concept.state === "confirmed"} onClick={() => void transition("promote")}>
                      Promote
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy || concept.state !== "confirmed"}
                      onClick={() => void transition("demote")}
                    >
                      Demote
                    </Button>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => setEditing(true)}>
                      Edit
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-danger-fg"
                      disabled={busy}
                      onClick={() => setConfirming(true)}
                    >
                      Tombstone
                    </Button>
                  </>
                ) : null}
                {canWrite || CONCEPT_PAGE ? (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button size="sm" variant="ghost" className="ml-auto">
                        <MoreHorizontal className="h-4 w-4" aria-hidden />
                        <span className="sr-only">More actions</span>
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      {canWrite ? <DropdownMenuItem onSelect={() => setMerging(true)}>Merge into…</DropdownMenuItem> : null}
                      {onOpenInMap ? (
                        <DropdownMenuItem onSelect={() => onOpenInMap(concept.concept_id)}>Open in map</DropdownMenuItem>
                      ) : null}
                      {CONCEPT_PAGE ? (
                        <DropdownMenuItem asChild>
                          <a href={CONCEPT_PAGE(concept.concept_id)}>Open full page</a>
                        </DropdownMenuItem>
                      ) : null}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ) : onOpenInMap ? (
                  <Button size="sm" variant="outline" onClick={() => onOpenInMap(concept.concept_id)}>
                    Open in map
                  </Button>
                ) : null}
              </>
            )}
          </footer>
        ) : null}
      </SheetContent>
      {concept ? (
        <>
          <ConfirmDialog
            open={confirming}
            onOpenChange={setConfirming}
            title="Tombstone this concept?"
            description={`${concept.name} is tombstoned and leaves the graph. You can't undo this from the admin UI.`}
            confirmLabel="Tombstone"
            reason={{ defaultValue: "admin review" }}
            busy={busy}
            onConfirm={(reason) =>
              void run(
                () =>
                  writeConcept(
                    `concepts/${concept.concept_id}`,
                    "DELETE",
                    { reason },
                    "tombstone this concept",
                    "Concept tombstoned",
                  ),
                () => {
                  setConfirming(false);
                  onTombstoned();
                },
              ).finally(() => setConfirming(false))
            }
          />
          <ConceptPicker
            open={merging}
            onOpenChange={setMerging}
            into={{ id: concept.concept_id, name: concept.name }}
            onMerged={onChanged}
          />
        </>
      ) : null}
    </Sheet>
  );
}

// The summary comes with the community read, not the detail payload. It is best
// effort: a failed read leaves the panel without one.
function useCommunitySummary(concept: ConceptDetail | null): string | null {
  const conceptId = concept?.concept_id ?? null;
  const communityId = concept?.community?.id ?? null;
  const [read, setRead] = useState<{ key: string; summary: string | null } | null>(null);
  useEffect(() => {
    if (!conceptId || !communityId) return;
    let active = true;
    const key = `${conceptId}|${communityId}`;
    fetch(`/api/proxy/graph/concepts/${conceptId}/community`, { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<ConceptCommunityResponse>) : null))
      .then((body) => active && setRead({ key, summary: body?.community?.summary ?? null }))
      .catch(() => active && setRead({ key, summary: null }));
    return () => {
      active = false;
    };
  }, [conceptId, communityId]);
  return conceptId && communityId && read?.key === `${conceptId}|${communityId}` ? read.summary : null;
}

/** The shared concept panel: reads the concept named by `concept=` in the URL. */
export function ConceptPanel({
  canWrite,
  onOpenInMap,
  onShowCommunity,
  kinds,
}: {
  canWrite: boolean;
  onOpenInMap?: (conceptId: string) => void;
  onShowCommunity?: (conceptId: string) => void;
  /** Ontology screens: show the concept's kind and trail. */
  kinds?: readonly ConceptKind[];
}) {
  const panel = useConceptPanel();
  const router = useRouter();
  const [reload, setReload] = useState(0);
  const load = useConceptLoad(panel.conceptId, reload);
  const concept = load.status === "ready" ? load.concept : null;
  const documents = useDocumentsLoad(concept, reload);
  const communitySummary = useCommunitySummary(concept);
  return (
    <ConceptPanelView
      open={panel.conceptId !== null}
      onClose={panel.close}
      load={load}
      documents={documents}
      canWrite={canWrite}
      canGoBack={panel.canGoBack}
      onBack={panel.back}
      onNavigate={panel.swap}
      onRetry={() => setReload((r) => r + 1)}
      onChanged={() => {
        setReload((r) => r + 1);
        router.refresh();
      }}
      onTombstoned={() => {
        panel.close();
        router.refresh();
      }}
      onOpenInMap={onOpenInMap}
      returnFocus={panel.opener}
      communitySummary={communitySummary}
      onShowCommunity={onShowCommunity}
      kinds={kinds}
    />
  );
}
