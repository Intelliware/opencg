"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { GraphContextNode, GraphContextRole, SandboxGraphContextEvent } from "@opencg/shared";
import type { LinkObject, NodeObject } from "react-force-graph-2d";

import { cn } from "@/lib/utils";
import { nodeReason } from "@/lib/sandbox";

export interface ContextGraphProps {
  graph: SandboxGraphContextEvent;
  /** The node the user chose, from the list or the canvas. */
  selectedId?: string | null;
  /** Nodes linked to the fragment the user chose; drawn and listed as emphasised. */
  highlightedIds?: ReadonlySet<string>;
  onSelect?: (conceptId: string | null) => void;
  /** The navigation path's visit numbers per concept, drawn over the nodes and named in the list. */
  visitNumbers?: ReadonlyMap<string, readonly number[]>;
  /** False where the note about retrieval adding no graph context would not apply (the Agent page). */
  retrievalNote?: boolean;
}

const ROLES: readonly GraphContextRole[] = ["used", "retrieval", "linked"];

const ROLE_LABEL: Record<GraphContextRole, string> = {
  used: "Used by the model",
  retrieval: "Added by retrieval",
  linked: "Linked to your sources (not used to build this answer)",
};

// The second cue besides colour: the shape of the swatch and of the canvas mark.
const ROLE_SWATCH: Record<GraphContextRole, string> = {
  used: "h-3 w-3 rounded-full bg-info",
  retrieval: "h-3 w-3 rotate-45 bg-success",
  linked: "h-3 w-3 rounded-full border-2 border-dashed border-fg-muted",
};

const ROLE_TOKEN: Record<GraphContextRole, string> = { used: "info", retrieval: "success", linked: "fg-muted" };

type Palette = Record<GraphContextRole | "label" | "ring" | "edge", string>;

// The canvas cannot use a class, so it reads the tokens from the document's
// computed style, as the /graph page does, and re-reads them on a theme change.
function readPalette(): Palette {
  const styles = getComputedStyle(document.documentElement);
  const colour = (token: string) => `hsl(${styles.getPropertyValue(`--${token}`).trim()})`;
  return {
    used: colour(ROLE_TOKEN.used),
    retrieval: colour(ROLE_TOKEN.retrieval),
    linked: colour(ROLE_TOKEN.linked),
    label: colour("fg"),
    ring: colour("ring"),
    edge: colour("border-strong"),
  };
}

interface MarkData {
  id: string;
  name: string;
  role: GraphContextRole;
}
type FgNode = NodeObject<MarkData>;
type FgLink = LinkObject<MarkData, { role: GraphContextRole; confirmed: boolean }>;

const CANVAS_HEIGHT = 288;

function sentenceCount(n: number, one: string, many: string) {
  return `${n} ${n === 1 ? one : many}`;
}

/**
 * The graph involved in one answer, drawn by role with a keyboard-reachable list
 * of the same nodes beside it (design D15, D16). Concept names are plain text.
 */
export function ContextGraph({ graph, selectedId = null, highlightedIds, onSelect, visitNumbers, retrievalNote = true }: ContextGraphProps) {
  const [FG, setFG] = useState<React.ComponentType<Record<string, unknown>> | null>(null);
  useEffect(() => {
    let active = true;
    import("react-force-graph-2d").then((mod) => {
      if (active) setFG(() => mod.default as unknown as React.ComponentType<Record<string, unknown>>);
    });
    return () => {
      active = false;
    };
  }, []);

  const [palette, setPalette] = useState<Palette | null>(null);
  useEffect(() => {
    const update = () => setPalette(readPalette());
    update();
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);

  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(400);
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth || 400));
    observer.observe(el);
    return () => observer.disconnect();
  }, [graph.nodes.length]);

  const graphData = useMemo(() => {
    const ids = new Set(graph.nodes.map((n) => n.concept_id));
    return {
      nodes: graph.nodes.map((n) => ({ id: n.concept_id, name: n.name, role: n.role })),
      // An edge whose end was left out by the cap has nothing to attach to.
      links: graph.edges
        .filter((e) => ids.has(e.source) && ids.has(e.target))
        .map((e) => ({ source: e.source, target: e.target, role: e.role, confirmed: e.confirmed })),
    };
  }, [graph]);

  const drawNode = useCallback(
    (node: FgNode, ctx: CanvasRenderingContext2D, globalScale: number) => {
      if (!palette) return;
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const role = node.role as GraphContextRole;
      const r = 6;
      const marked = node.id === selectedId || highlightedIds?.has(String(node.id));
      ctx.beginPath();
      if (role === "retrieval") {
        ctx.moveTo(x, y - r - 1);
        ctx.lineTo(x + r + 1, y);
        ctx.lineTo(x, y + r + 1);
        ctx.lineTo(x - r - 1, y);
        ctx.closePath();
      } else {
        ctx.arc(x, y, r, 0, 2 * Math.PI);
      }
      if (role === "linked") {
        ctx.setLineDash([2 / globalScale, 2 / globalScale]);
        ctx.lineWidth = 1.5 / globalScale;
        ctx.strokeStyle = palette.linked;
        ctx.stroke();
        ctx.setLineDash([]);
      } else {
        ctx.fillStyle = palette[role];
        ctx.fill();
      }
      if (marked) {
        ctx.beginPath();
        ctx.arc(x, y, r + 3, 0, 2 * Math.PI);
        ctx.lineWidth = 2 / globalScale;
        ctx.strokeStyle = palette.ring;
        ctx.stroke();
      }
      const fontSize = Math.max(10 / globalScale, 2.5);
      ctx.font = `${fontSize}px ui-sans-serif, system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillStyle = palette.label;
      ctx.fillText(String(node.name), x, y + r + 3);
      const visits = visitNumbers?.get(String(node.id));
      if (visits?.length) {
        ctx.font = `bold ${Math.max(11 / globalScale, 3)}px ui-sans-serif, system-ui, sans-serif`;
        ctx.textBaseline = "bottom";
        ctx.fillText(visits.join(","), x, y - r - 2);
      }
    },
    [palette, selectedId, highlightedIds, visitNumbers],
  );

  const retrievalAdded = graph.nodes.some((n) => n.role === "retrieval");
  const byRole = ROLES.map((role) => ({ role, nodes: graph.nodes.filter((n) => n.role === role) })).filter((g) => g.nodes.length);
  const omitted = graph.omitted_nodes + graph.omitted_edges;

  return (
    <div className="space-y-4">
      <ul aria-label="Legend" className="space-y-1 text-xs">
        {ROLES.map((role) => (
          <li key={role} className="flex items-center gap-2">
            <span className={ROLE_SWATCH[role]} aria-hidden />
            {ROLE_LABEL[role]}
          </li>
        ))}
      </ul>
      {retrievalNote && !retrievalAdded ? (
        <p className="text-xs text-fg-muted">{"Retrieval doesn't add graph context yet, so nothing here was added by retrieval."}</p>
      ) : null}

      {graph.nodes.length ? (
        <div
          ref={containerRef}
          role="img"
          aria-label={`Graph of ${sentenceCount(graph.nodes.length, "concept", "concepts")}; the list below has the same concepts`}
          className="w-full overflow-hidden rounded-lg border bg-muted/20"
          style={{ height: CANVAS_HEIGHT }}
        >
          {FG && palette ? (
            <FG
              graphData={graphData}
              width={width}
              height={CANVAS_HEIGHT}
              nodeId="id"
              nodeCanvasObject={drawNode}
              nodePointerAreaPaint={(n: FgNode, color: string, ctx: CanvasRenderingContext2D) => {
                ctx.fillStyle = color;
                ctx.beginPath();
                ctx.arc(n.x ?? 0, n.y ?? 0, 9, 0, 2 * Math.PI);
                ctx.fill();
              }}
              linkColor={() => palette.edge}
              linkLineDash={(l: FgLink) => (l.confirmed ? null : [3, 3])}
              linkWidth={1}
              linkDirectionalArrowLength={3}
              linkDirectionalArrowRelPos={1}
              onNodeClick={(n: FgNode) => onSelect?.(n.id === selectedId ? null : String(n.id))}
              onBackgroundClick={() => onSelect?.(null)}
              cooldownTicks={100}
            />
          ) : (
            <div className="flex h-full items-center justify-center text-sm text-fg-muted">Preparing graph…</div>
          )}
        </div>
      ) : (
        <p className="rounded-lg border border-dashed p-4 text-center text-sm text-fg-muted">
          No concepts were involved in this answer.
        </p>
      )}

      {omitted > 0 ? (
        <p className="text-xs text-fg-muted">
          {[
            graph.omitted_nodes ? `${sentenceCount(graph.omitted_nodes, "more concept was", "more concepts were")} left out` : null,
            graph.omitted_edges ? `${sentenceCount(graph.omitted_edges, "more relationship was", "more relationships were")} left out` : null,
          ]
            .filter(Boolean)
            .join(", and ")}
          .{" "}
          <Link href="/graph" className="text-primary underline underline-offset-2">
            Explore the full graph
          </Link>
        </p>
      ) : null}

      {byRole.map(({ role, nodes }) => (
        <section key={role} aria-labelledby={`graph-group-${role}`} className="space-y-1">
          <h4 id={`graph-group-${role}`} className="text-sm font-semibold">
            {ROLE_LABEL[role]}
          </h4>
          <ul className="space-y-1">
            {nodes.map((n) => (
              <NodeItem
                key={n.concept_id}
                node={n}
                reason={nodeReason(n, graph.nodes)}
                selected={n.concept_id === selectedId}
                highlighted={highlightedIds?.has(n.concept_id) ?? false}
                visits={visitNumbers?.get(n.concept_id)}
                onSelect={onSelect}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function NodeItem({
  node,
  reason,
  selected,
  highlighted,
  visits,
  onSelect,
}: {
  visits?: readonly number[];
  node: GraphContextNode;
  reason: string;
  selected: boolean;
  highlighted: boolean;
  onSelect?: (conceptId: string | null) => void;
}) {
  return (
    <li
      id={node.label ? `node-${node.label}` : undefined}
      data-highlighted={highlighted || undefined}
      data-selected={selected || undefined}
      className={cn("rounded-md border p-2 text-sm", (selected || highlighted) && "border-primary ring-2 ring-primary/40")}
    >
      <button
        type="button"
        aria-pressed={selected}
        onClick={() => onSelect?.(selected ? null : node.concept_id)}
        className="block w-full break-words rounded text-left font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {node.label ? <span className="mr-1.5 font-mono text-xs text-fg-muted">{node.label}</span> : null}
        {node.name}
        <span className="sr-only">{`, ${ROLE_LABEL[node.role]}`}</span>
      </button>
      <p className="text-xs text-fg-muted">{reason}</p>
      {visits?.length ? <p className="text-xs text-fg-muted">{`Visit ${visits.join(", ")} on the path`}</p> : null}
      <Link
        href={`/graph?concept=${encodeURIComponent(node.concept_id)}`}
        className="text-xs text-primary underline underline-offset-2"
      >
        Open on the graph page
        <span className="sr-only">{` for ${node.name}`}</span>
      </Link>
    </li>
  );
}
