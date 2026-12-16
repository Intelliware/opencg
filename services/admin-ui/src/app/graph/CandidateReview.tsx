"use client";

import type { EdgeFacets, EdgeListItem, RelationshipType } from "@opencg/shared";
import { CheckCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { BulkActionBar } from "@/components/BulkActionBar";
import { CandidateEdgeRow, candidateSentence } from "@/components/CandidateEdgeRow";
import { CandidateFilters, type CandidateFilterName, type CandidateFilterValues } from "@/components/CandidateFilters";
import { CandidateGroup } from "@/components/CandidateGroup";
import { confidenceVaries } from "@/components/ConfidenceBar";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { EditTypeDialog } from "@/components/EditTypeDialog";
import { EmptyState } from "@/components/EmptyState";
import { ListPager } from "@/components/ListPager";
import { Button } from "@/components/ui/button";
import { adminWrite } from "@/lib/admin-write";
import { useConceptPanel } from "@/lib/concept-panel";
import { PAGE_SIZE, pageHref, pageOffset } from "@/lib/paging";
import { runLimited } from "@/lib/run-limited";
import { CANDIDATE_REVIEW_EVENT, type CandidateCommand } from "@/lib/shortcuts";

export const REJECT_REASON = "rejected in candidate review";
/** Writes in flight at once during a bulk review. */
export const BULK_CONCURRENCY = 4;

type Verb = "promote" | "reject";

interface Group {
  documentId: string;
  title: string | null;
  rows: EdgeListItem[];
}

/** The URL parameters of the queue as filtered, for links and the pager. */
export function candidateParams(filters: CandidateFilterValues): Record<string, string | undefined> {
  return {
    tab: "candidates",
    type: filters.type,
    document: filters.document,
    extractor: filters.extractor,
    sort: filters.sort === "document" ? undefined : filters.sort,
  };
}

/**
 * Rows under their first document in the facets' order, which is the order
 * `sort=document` lists them in; any other sort is one flat list.
 */
function groupRows(rows: EdgeListItem[], facets: EdgeFacets | undefined): Group[] {
  const order = new Map(facets?.documents.map((d, i) => [d.value, i]) ?? []);
  const groups = new Map<string, Group>();
  for (const row of rows) {
    const refs = row.evidence ?? [];
    const first =
      [...refs].sort((a, b) => (order.get(a.document_id) ?? Infinity) - (order.get(b.document_id) ?? Infinity))[0] ?? null;
    const documentId = first?.document_id ?? "";
    const group = groups.get(documentId) ?? { documentId, title: first?.document_title ?? null, rows: [] };
    group.rows.push(row);
    groups.set(documentId, group);
  }
  return [...groups.values()];
}

export function CandidateReview({
  items,
  facets,
  page,
  hasMore,
  filters,
  vocabulary,
  canWrite,
}: {
  items: readonly EdgeListItem[];
  facets?: EdgeFacets;
  page: number;
  hasMore: boolean;
  filters: CandidateFilterValues;
  vocabulary: readonly RelationshipType[];
  canWrite: boolean;
}) {
  const router = useRouter();
  const panel = useConceptPanel();
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set());
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [errors, setErrors] = useState<ReadonlyMap<string, string>>(new Map());
  const [busy, setBusy] = useState(false);
  const [current, setCurrent] = useState(0);
  const [rejecting, setRejecting] = useState<{ ids: string[]; bulk: boolean } | null>(null);
  const [editing, setEditing] = useState<EdgeListItem | null>(null);
  const anchor = useRef<string | null>(null);
  const rowElements = useRef(new Map<string, HTMLElement>());
  const container = useRef<HTMLDivElement>(null);
  const pendingFocus = useRef<number | null>(null);

  const visible = useMemo(() => items.filter((edge) => !removed.has(edge.edge_id)), [items, removed]);
  const grouped = filters.sort === "document";
  const groups = useMemo(() => (grouped ? groupRows(visible, facets) : null), [grouped, visible, facets]);
  // The keyboard's order is the order on screen.
  const ordered = useMemo(() => (groups ? groups.flatMap((g) => g.rows) : visible), [groups, visible]);
  const currentIndex = Math.min(current, Math.max(ordered.length - 1, 0));
  const showConfidence = confidenceVaries(facets);
  const descriptions = useMemo(() => new Map(vocabulary.map((t) => [t.name, t.description])), [vocabulary]);
  const params = candidateParams(filters);
  const filtered = Boolean(filters.type || filters.document || filters.extractor);
  const clearHref = pageHref("/graph", { tab: "candidates", sort: params.sort }, 1);

  const focusRow = useCallback(
    (index: number) => {
      const edge = ordered[Math.min(Math.max(index, 0), ordered.length - 1)];
      if (!edge) return;
      setCurrent(ordered.indexOf(edge));
      rowElements.current.get(edge.edge_id)?.focus();
    },
    [ordered],
  );

  // After a promote or reject, the keyboard moves on to the row that took its place.
  useEffect(() => {
    if (pendingFocus.current === null) return;
    const index = pendingFocus.current;
    pendingFocus.current = null;
    focusRow(index);
  }, [focusRow]);

  // Clearing the last row of a later page goes back a page rather than to an empty one.
  const previousPage = pageHref("/graph", params, page - 1);
  const pageCleared = page > 1 && items.length > 0 && visible.length === 0;
  useEffect(() => {
    if (pageCleared) router.replace(previousPage);
  }, [pageCleared, previousPage, router]);

  async function review(ids: string[], verb: Verb, bulk: boolean) {
    if (!ids.length) return;
    const firstIndex = Math.min(...ids.map((id) => ordered.findIndex((edge) => edge.edge_id === id)));
    setBusy(true);
    const results = await runLimited(ids, BULK_CONCURRENCY, async (id) => {
      const result =
        verb === "promote"
          ? await adminWrite(
              `/api/proxy/graph/edges/${id}/promote`,
              { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ reason: "admin review" }) },
              { action: "promote this relationship", success: bulk ? undefined : "Relationship promoted", toastErrors: !bulk },
            )
          : await adminWrite(
              `/api/proxy/graph/edges/${id}`,
              { method: "DELETE", headers: { "content-type": "application/json" }, body: JSON.stringify({ reason: REJECT_REASON }) },
              { action: "reject this relationship", success: bulk ? undefined : "Relationship rejected", toastErrors: !bulk },
            );
      return { id, result };
    });
    const done = results.filter((r) => r.result.ok).map((r) => r.id);
    const failed = results.flatMap((r) => (r.result.ok ? [] : [{ id: r.id, message: r.result.message }]));
    setRemoved((prev) => new Set([...prev, ...done]));
    setErrors((prev) => {
      const next = new Map(prev);
      for (const id of done) next.delete(id);
      for (const { id, message } of failed) next.set(id, message);
      return next;
    });
    setSelected((prev) => {
      if (bulk) return new Set(failed.map((f) => f.id));
      const next = new Set(prev);
      for (const id of done) next.delete(id);
      return next;
    });
    if (bulk) {
      const summary = `${done.length} ${verb === "promote" ? "promoted" : "rejected"}${failed.length ? `, ${failed.length} failed` : ""}`;
      if (failed.length) toast.error(summary);
      else toast.success(summary);
    } else if (done.length) {
      pendingFocus.current = firstIndex;
    }
    setBusy(false);
    if (done.length) router.refresh();
  }

  function toggle(id: string, range: boolean) {
    const from = anchor.current ? ordered.findIndex((edge) => edge.edge_id === anchor.current) : -1;
    const to = ordered.findIndex((edge) => edge.edge_id === id);
    setSelected((prev) => {
      const next = new Set(prev);
      if (range && from >= 0 && to >= 0) {
        for (const edge of ordered.slice(Math.min(from, to), Math.max(from, to) + 1)) next.add(edge.edge_id);
      } else if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
    anchor.current = id;
  }

  function selectGroup(rows: EdgeListItem[], on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const row of rows) {
        if (on) next.add(row.edge_id);
        else next.delete(row.edge_id);
      }
      return next;
    });
  }

  const command = useRef<(command: CandidateCommand) => void>(() => {});
  useEffect(() => {
    command.current = (name) => {
      const edge = ordered[currentIndex];
      if (!edge) return;
      const inList = [...rowElements.current.values()].some((row) => row.contains(document.activeElement));
      switch (name) {
        case "next":
        case "previous":
          // The first press lands on the current row; later ones move.
          focusRow(inList ? currentIndex + (name === "next" ? 1 : -1) : currentIndex);
          return;
        case "promote":
          if (canWrite && !busy) void review([edge.edge_id], "promote", false);
          return;
        case "reject":
          if (canWrite && !busy) setRejecting({ ids: [edge.edge_id], bulk: false });
          return;
        case "select":
        case "select-range":
          if (canWrite) toggle(edge.edge_id, name === "select-range");
          return;
      }
    };
  });
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const onCommand = (event: Event) => command.current((event as CustomEvent<CandidateCommand>).detail);
    element.addEventListener(CANDIDATE_REVIEW_EVENT, onCommand);
    return () => element.removeEventListener(CANDIDATE_REVIEW_EVENT, onCommand);
  }, []);

  function changeFilter(name: CandidateFilterName, value: string) {
    const next = { ...filters, [name]: value || undefined, sort: name === "sort" ? (value as CandidateFilterValues["sort"]) : filters.sort };
    router.push(pageHref("/graph", candidateParams(next), 1));
  }

  const offset = pageOffset(page, PAGE_SIZE);
  const facetDocs = facets?.documents ?? [];
  function groupStart(documentId: string): number {
    let start = 0;
    for (const doc of facetDocs) {
      if (doc.value === documentId) return start;
      start += doc.grouped;
    }
    return start;
  }

  const row = (edge: EdgeListItem) => {
    const index = ordered.indexOf(edge);
    return (
      <CandidateEdgeRow
        key={edge.edge_id}
        edge={edge}
        typeDescription={descriptions.get(edge.type)}
        showConfidence={showConfidence}
        current={index === currentIndex}
        selected={selected.has(edge.edge_id)}
        error={errors.get(edge.edge_id)}
        busy={busy}
        onFocusRow={() => setCurrent(index)}
        onOpenConcept={(id, trigger) => panel.open(id, trigger)}
        rowRef={(element) => {
          if (element) rowElements.current.set(edge.edge_id, element);
          else rowElements.current.delete(edge.edge_id);
        }}
        {...(canWrite
          ? {
              onToggle: (range: boolean) => toggle(edge.edge_id, range),
              onPromote: () => void review([edge.edge_id], "promote", false),
              onReject: () => setRejecting({ ids: [edge.edge_id], bulk: false }),
              onEditType: () => setEditing(edge),
            }
          : {})}
      />
    );
  };

  const rejectSentences = (rejecting?.ids ?? [])
    .map((id) => items.find((edge) => edge.edge_id === id))
    .filter((edge): edge is EdgeListItem => Boolean(edge))
    .map((edge) => `“${candidateSentence(edge)}”`);
  const rejectCount = rejecting?.ids.length ?? 0;

  return (
    <div ref={container} data-candidate-review className="space-y-4">
      <p className="max-w-3xl text-sm text-fg-muted">
        Candidates are relationships the extractor suggested from your documents.{" "}
        {canWrite
          ? "Promote one to confirm it and show it on the map. Reject removes it from this queue, and the audit log records the reason."
          : "An admin confirms or rejects them."}
      </p>
      <CandidateFilters facets={facets} values={filters} onChange={changeFilter} clearHref={clearHref} />
      {!showConfidence && visible.length > 0 && typeof facets?.confidence_min === "number" ? (
        <p className="text-sm text-fg-muted">
          Every candidate here has confidence {facets.confidence_min.toFixed(2)}, so it isn&rsquo;t shown. Judge them by their evidence.
        </p>
      ) : null}
      {visible.length ? (
        groups ? (
          <div className="space-y-6">
            {groups.map((group) => {
              const facet = facetDocs.find((doc) => doc.value === group.documentId);
              return (
                <CandidateGroup
                  key={group.documentId}
                  documentId={group.documentId}
                  title={facet?.title ?? group.title}
                  count={facet?.grouped ?? group.rows.length}
                  continued={facet ? groupStart(group.documentId) < offset : false}
                  rowCount={group.rows.length}
                  selectedCount={group.rows.filter((r) => selected.has(r.edge_id)).length}
                  onSelectAll={canWrite ? (on) => selectGroup(group.rows, on) : undefined}
                >
                  {group.rows.map(row)}
                </CandidateGroup>
              );
            })}
          </div>
        ) : (
          <ul className="divide-y">{visible.map(row)}</ul>
        )
      ) : page === 1 || items.length > 0 ? (
        <EmptyState
          icon={CheckCheck}
          title="Nothing to review"
          description={
            filtered ? "No candidate matches these filters." : "Every suggested relationship here has been promoted or rejected."
          }
        >
          <Button asChild variant="outline" size="sm">
            <Link href="/graph?tab=map">Open the map</Link>
          </Button>
          {filtered ? (
            <Button asChild variant="ghost" size="sm">
              <Link href={clearHref}>Clear filters</Link>
            </Button>
          ) : null}
        </EmptyState>
      ) : null}
      {canWrite ? (
        <BulkActionBar
          count={selected.size}
          busy={busy}
          onPromote={() => void review([...selected], "promote", true)}
          onReject={() => setRejecting({ ids: [...selected], bulk: true })}
          onClear={() => setSelected(new Set())}
        />
      ) : null}
      <ListPager path="/graph" params={params} page={page} count={items.length} hasMore={hasMore} noun="candidate relationships" />
      <ConfirmDialog
        open={rejecting !== null}
        onOpenChange={(open) => !open && setRejecting(null)}
        title={rejectCount === 1 ? "Reject this candidate?" : `Reject ${rejectCount} candidates?`}
        description={`${rejectSentences.slice(0, 3).join(", ")}${rejectCount > 3 ? ` and ${rejectCount - 3} more` : ""} ${
          rejectCount === 1 ? "leaves" : "leave"
        } the queue and ${rejectCount === 1 ? "is" : "are"} tombstoned with the reason “${REJECT_REASON}”. You can't undo this from the admin UI.`}
        confirmLabel={rejectCount === 1 ? "Reject" : `Reject ${rejectCount}`}
        busy={busy}
        onConfirm={() => {
          const target = rejecting;
          setRejecting(null);
          if (target) void review(target.ids, "reject", target.bulk);
        }}
      />
      {editing ? (
        <EditTypeDialog
          open
          onOpenChange={(open) => !open && setEditing(null)}
          edgeId={editing.edge_id}
          currentType={editing.type}
          fromName={editing.from_concept_name}
          toName={editing.to_concept_name}
          vocabulary={vocabulary}
          onSaved={() => router.refresh()}
        />
      ) : null}
    </div>
  );
}
