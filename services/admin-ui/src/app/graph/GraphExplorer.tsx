"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ConceptCommunityResponse } from "@opencg/shared";
import type { ForceGraphMethods, NodeObject, LinkObject } from "react-force-graph-2d";
import { CommunityLegend } from "@/components/CommunityLegend";
import { ConceptSearch } from "@/components/ConceptSearch";
import { MapConceptList } from "@/components/MapConceptList";
import { MapLegend } from "@/components/MapLegend";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  COMMUNITY_COLOURS,
  buildGraphModel,
  communitySlot,
  labelVisibility,
  type GraphNode,
  type TraverseData,
} from "./graph-model";
import { useConceptPanel } from "@/lib/concept-panel";
import { PolicyUnavailableError, throwIfPolicyUnavailable } from "@/lib/policy";
import { checkProxyAuth } from "@/lib/proxy-client";

type FgNode = NodeObject<GraphNode>;
type FgLink = LinkObject<GraphNode, { type: string; state: string }>;

const DEGREE_THRESHOLD = 4;
const ZOOM_LABEL_ALL = 1.5;
const SETTLE_MS = 400;

// The canvas cannot use a class, so it reads the same tokens through the
// document's computed style and re-reads them when the theme changes.
const CANVAS_TOKENS = {
  confirmed: "success",
  candidate: "warning",
  linkConfirmed: "border-strong",
  linkCandidate: "warning",
  label: "fg",
  ring: "ring",
} as const;

type Palette = Record<keyof typeof CANVAS_TOKENS, string> & {
  // Index 0 is community slot 1: a fill and the colour that reads on it.
  community: { fill: string; edge: string }[];
};

function readPalette(): Palette {
  const styles = getComputedStyle(document.documentElement);
  const hsl = (token: string) => `hsl(${styles.getPropertyValue(`--${token}`).trim()})`;
  const entries = Object.entries(CANVAS_TOKENS).map(([role, token]) => [role, hsl(token)]);
  const community = Array.from({ length: COMMUNITY_COLOURS }, (_, i) => ({
    fill: hsl(`community-${i + 1}`),
    edge: hsl(`community-${i + 1}-fg`),
  }));
  return { ...(Object.fromEntries(entries) as Omit<Palette, "community">), community };
}

async function fetchTraverse(
  conceptId: string,
  depth: number,
  includeCandidates: boolean,
): Promise<TraverseData> {
  const qs = new URLSearchParams({ concept_id: conceptId, depth: String(depth) });
  if (includeCandidates) qs.set("include_candidates", "true");
  const res = await fetch(`/api/proxy/graph/traverse?${qs}`, { cache: "no-store" });
  const auth = await checkProxyAuth(res, "explore the graph");
  if (auth.kind === "denied") throw new Error(auth.message);
  await throwIfPolicyUnavailable(res);
  if (!res.ok) throw new Error(`traverse failed (${res.status})`);
  return (await res.json()) as TraverseData;
}

// The whole community of a concept, shaped like a traversal so the Map draws it
// the same way. A concept with no community comes back as an empty view.
async function fetchCommunity(conceptId: string): Promise<ConceptCommunityResponse> {
  const res = await fetch(`/api/proxy/graph/concepts/${conceptId}/community`, { cache: "no-store" });
  const auth = await checkProxyAuth(res, "view this community");
  if (auth.kind === "denied") throw new Error(auth.message);
  await throwIfPolicyUnavailable(res);
  if (!res.ok) throw new Error(`community failed (${res.status})`);
  return (await res.json()) as ConceptCommunityResponse;
}

const plural = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

function syncUrl(focus: string, depth: number, includeCandidates: boolean, community: string | null) {
  const qs = new URLSearchParams(window.location.search);
  qs.set("tab", "map");
  qs.set("focus", focus);
  qs.set("depth", String(depth));
  if (includeCandidates) qs.set("candidates", "1");
  else qs.delete("candidates");
  if (community) qs.set("community", community);
  else qs.delete("community");
  window.history.replaceState(null, "", `${window.location.pathname}?${qs}`);
}

export function GraphExplorer({
  initialFocus,
  initialDepth,
  initialCandidates,
  communityOf,
  onCommunityChange,
}: {
  initialFocus: string | null;
  initialDepth: number;
  initialCandidates: boolean;
  /** The concept whose whole community the Map shows, or null for a neighbourhood. Owned by the parent so the concept panel can switch it. */
  communityOf: string | null;
  onCommunityChange: (conceptId: string | null) => void;
}) {
  const [focus, setFocus] = useState<string | null>(initialFocus);
  const [depth, setDepth] = useState(initialDepth);
  const [includeCandidates, setIncludeCandidates] = useState(initialCandidates);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [data, setData] = useState<TraverseData>({ nodes: [], edges: [] });
  const [error, setError] = useState<string | null>(null);
  const [policyUnavailable, setPolicyUnavailable] = useState(false);
  const [loading, setLoading] = useState(false);

  const [hoverId, setHoverId] = useState<string | null>(null);
  const panel = useConceptPanel();
  const selectedId = panel.conceptId;

  // Load the force-graph component on the client only (it touches `window`).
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

  // Canvas colours follow the theme: next-themes toggles `dark` on <html>, so
  // watching that class is enough to re-read the tokens and redraw.
  const [palette, setPalette] = useState<Palette | null>(null);
  useEffect(() => {
    const update = () => setPalette(readPalette());
    update();
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);

  const fgRef = useRef<ForceGraphMethods<FgNode, FgLink> | undefined>(undefined);
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 800, height: 560 });
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => {
      setSize({ width: el.clientWidth, height: el.clientHeight });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Fetch the neighbourhood whenever the focus / depth / candidate filter changes.
  useEffect(() => {
    if (!focus) return;
    // Sync before fetching: a replaceState that lands after a slow traverse can
    // override a sidebar navigation the user started in the meantime.
    syncUrl(focus, depth, includeCandidates, communityOf);
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading flag for the fetch this effect starts; the result arrives asynchronously
    setLoading(true);
    setError(null);
    setPolicyUnavailable(false);
    const load: Promise<TraverseData> = communityOf
      ? fetchCommunity(communityOf).then(({ community }) => ({
          nodes: (community?.nodes ?? []).map((n) => ({ ...n, community_id: n.community_id ?? community?.id })),
          edges: community?.edges ?? [],
          communities: community ? [{ id: community.id, label: community.label, size: community.size }] : [],
        }))
      : fetchTraverse(focus, depth, includeCandidates);
    load
      .then((traverse) => {
        if (!active) return;
        setHighlightId(null);
        setData(traverse);
      })
      .catch((e: unknown) => {
        if (!active) return;
        setData({ nodes: [], edges: [] });
        if (e instanceof PolicyUnavailableError) setPolicyUnavailable(true);
        else setError(e instanceof Error ? e.message : "traverse failed");
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [focus, depth, includeCandidates, communityOf]);

  // Walking to another concept inside the panel moves the map behind it.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the panel's concept (in the URL) drives the map's focus
    if (selectedId && !communityOf) setFocus(selectedId);
  }, [selectedId, communityOf]);

  // "Show community" in the panel sets `communityOf`: focus follows it.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the parent's community choice drives the map's focus
    if (communityOf) setFocus(communityOf);
  }, [communityOf]);

  const model = useMemo(() => buildGraphModel(data, focus), [data, focus]);

  // force-graph mutates node/link objects, so hand it fresh clones each change.
  const graphData = useMemo(
    () => ({
      nodes: model.nodes.map((n) => ({ ...n })),
      links: model.links.map((l) => ({ ...l })),
    }),
    [model],
  );

  // Zoom-independent label set; the zoom rule is applied per frame below.
  const baseLabels = useMemo(
    () => labelVisibility(model, { focusId: focus, selectedId, hoverId, degreeThreshold: DEGREE_THRESHOLD }),
    [model, focus, selectedId, hoverId],
  );

  const neighbours = useMemo(
    () => (hoverId ? model.adjacency.get(hoverId) ?? new Set<string>() : null),
    [model, hoverId],
  );

  const drawNode = useCallback(
    (node: FgNode, ctx: CanvasRenderingContext2D, globalScale: number) => {
      if (!palette) return;
      const x = node.x ?? 0;
      const y = node.y ?? 0;
      const radius = node.isFocus ? 7 : 3 + Math.min(node.degree, 8) * 0.6;
      const hoverDim = neighbours && node.id !== hoverId && !neighbours.has(node.id);
      const legendDim = highlightId !== null && node.communityId !== highlightId;
      const slot = communitySlot(node.communityId);
      const colours = slot ? palette.community[slot - 1] : null;

      ctx.globalAlpha = hoverDim || legendDim ? 0.25 : 1;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, 2 * Math.PI);
      // A community fills the node; no community keeps today's neutral fill.
      ctx.fillStyle = colours ? colours.fill : node.state === "candidate" ? palette.candidate : palette.confirmed;
      ctx.fill();
      if (colours) {
        ctx.lineWidth = 1 / globalScale;
        ctx.strokeStyle = colours.edge;
        ctx.stroke();
      }
      // Candidate styling stays on top of the community fill: a dashed amber ring.
      if (node.state === "candidate" && colours) {
        ctx.lineWidth = 1.5 / globalScale;
        ctx.strokeStyle = palette.candidate;
        ctx.setLineDash([2 / globalScale, 2 / globalScale]);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      if (node.isFocus) {
        ctx.lineWidth = 2 / globalScale;
        ctx.strokeStyle = palette.ring;
        ctx.stroke();
      }

      if (globalScale >= ZOOM_LABEL_ALL || baseLabels.has(node.id)) {
        const fontSize = Math.max(10 / globalScale, 2.5);
        ctx.font = `${node.isFocus ? "bold " : ""}${fontSize}px ui-sans-serif, system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        ctx.fillStyle = palette.label;
        ctx.fillText(node.name, x, y + radius + 1);
      }
      ctx.globalAlpha = 1;
    },
    [baseLabels, neighbours, hoverId, palette, highlightId],
  );

  const linkColor = useCallback(
    (link: FgLink) =>
      link.state === "candidate" ? palette?.linkCandidate ?? "" : palette?.linkConfirmed ?? "",
    [palette],
  );

  const linkDash = useCallback(
    (link: FgLink) => (link.state === "candidate" ? [3, 3] : null),
    [],
  );

  // A node click, list row or search pick re-seeds the traversal around the
  // concept and opens its panel; focus returns to the trigger (the map for a
  // node or a search pick) when the panel closes.
  const { open: openPanel } = panel;
  const focusConcept = useCallback(
    (conceptId: string, opener?: HTMLElement) => {
      setFocus(conceptId);
      onCommunityChange(null);
      // The map's focus replaces the current entry first, so Back from the
      // panel's entry lands on the map as it is now.
      syncUrl(conceptId, depth, includeCandidates, null);
      openPanel(conceptId, opener ?? containerRef.current);
    },
    [openPanel, depth, includeCandidates, onCommunityChange],
  );

  // In a community view a click opens the panel only, so the view stays on the community.
  const selectConcept = useCallback(
    (conceptId: string, opener?: HTMLElement) =>
      communityOf ? openPanel(conceptId, opener ?? containerRef.current) : focusConcept(conceptId, opener),
    [communityOf, focusConcept, openPanel],
  );
  const onNodeClick = useCallback((node: FgNode) => selectConcept(node.id), [selectConcept]);

  const listed = useMemo(
    () => model.nodes.map((n) => ({ id: n.id, name: n.name, state: n.state, connections: n.degree })),
    [model],
  );
  const focusName = model.nodes.find((n) => n.isFocus)?.name;
  const mapLabel = `Map of ${plural(model.nodes.length, "concept")} and ${plural(model.links.length, "relationship")}${focusName ? ` around ${focusName}` : ""}`;
  const drawn = Boolean(FG) && !error && !policyUnavailable;

  const onEngineStop = useCallback(() => {
    // The simulation itself settles the layout and is not decoration, so it
    // runs either way; only the camera glide is motion.
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    fgRef.current?.zoomToFit(reduced ? 0 : SETTLE_MS, 60);
  }, []);

  if (!focus) {
    return (
      <div className="rounded-lg border border-dashed p-8 text-center text-sm text-muted-foreground">
        No concept to explore yet. Add concepts on the Concepts tab, then open the Map.
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted-foreground">Depth</span>
          {[1, 2, 3].map((d) => (
            <Button
              key={d}
              size="sm"
              variant={depth === d ? "default" : "outline"}
              onClick={() => setDepth(d)}
            >
              {d}
            </Button>
          ))}
          <label className="inline-flex items-center gap-2 text-sm">
            <Switch checked={includeCandidates} onChange={(event) => setIncludeCandidates(event.target.checked)} />
            Show candidate relationships
          </label>
          {communityOf ? (
            <Button size="sm" variant="outline" onClick={() => onCommunityChange(null)}>
              Back to neighbourhood
            </Button>
          ) : null}
          {loading ? <span className="text-xs text-muted-foreground">Loading…</span> : null}
          {error ? <span className="text-xs text-danger-fg">{error}</span> : null}
          <div className="ml-auto">
            <ConceptSearch onSelect={(conceptId) => focusConcept(conceptId)} />
          </div>
        </div>
        <MapLegend />
        <CommunityLegend
          communities={data.communities ?? []}
          activeId={highlightId}
          onSelect={setHighlightId}
        />
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_18rem]">
          <div
            ref={containerRef}
            // Focus returns here when the concept panel closes.
            tabIndex={-1}
            role={drawn ? "img" : undefined}
            aria-label={drawn ? mapLabel : undefined}
            className="h-[560px] w-full overflow-hidden rounded-lg border bg-muted/20 focus:outline-none"
          >
            {policyUnavailable ? (
              <div className="flex h-full items-center justify-center p-6">
                <PolicyUnavailable />
              </div>
            ) : FG && !error ? (
              <FG
                ref={fgRef as unknown as React.Ref<unknown>}
                graphData={graphData}
                width={size.width}
                height={size.height}
                nodeId="id"
                nodeRelSize={4}
                nodeCanvasObject={drawNode}
                nodePointerAreaPaint={(node: FgNode, color: string, ctx: CanvasRenderingContext2D) => {
                  ctx.fillStyle = color;
                  ctx.beginPath();
                  ctx.arc(node.x ?? 0, node.y ?? 0, 8, 0, 2 * Math.PI);
                  ctx.fill();
                }}
                linkColor={linkColor}
                linkLineDash={linkDash}
                linkWidth={1}
                linkDirectionalArrowLength={3}
                linkDirectionalArrowRelPos={1}
                onNodeClick={onNodeClick}
                onNodeHover={(node: FgNode | null) => setHoverId(node ? node.id : null)}
                onEngineStop={onEngineStop}
                cooldownTicks={120}
              />
            ) : (
              <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                {error ? "Could not load the graph." : "Preparing graph…"}
              </div>
            )}
          </div>
          <MapConceptList concepts={listed} currentId={focus} onSelect={selectConcept} className="max-h-80 lg:max-h-none lg:h-[560px]" />
        </div>
      </div>
    </div>
  );
}
