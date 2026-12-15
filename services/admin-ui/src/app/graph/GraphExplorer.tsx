"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ConceptCommunityResponse, ConceptDetail as ConceptDetailType } from "@opencg/shared";
import type { ForceGraphMethods, NodeObject, LinkObject } from "react-force-graph-2d";
import { CommunityLegend } from "@/components/CommunityLegend";
import { ConceptDetail } from "@/components/ConceptDetail";
import { ConceptSearch } from "@/components/ConceptSearch";
import { PolicyUnavailable } from "@/components/PolicyUnavailable";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  COMMUNITY_COLOURS,
  buildGraphModel,
  communitySlot,
  labelVisibility,
  type GraphNode,
  type TraverseData,
} from "./graph-model";
import { PolicyUnavailableError, isPolicyUnavailable, throwIfPolicyUnavailable } from "@/lib/policy";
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

async function fetchDetail(conceptId: string): Promise<ConceptDetailType | null> {
  const res = await fetch(`/api/proxy/graph/concepts/${conceptId}`, { cache: "no-store" });
  await checkProxyAuth(res, "view this concept");
  if (!res.ok || (await isPolicyUnavailable(res))) return null;
  return (await res.json()) as ConceptDetailType;
}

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
  initialCommunity = null,
}: {
  initialFocus: string | null;
  initialDepth: number;
  initialCandidates: boolean;
  /** A concept id whose whole community the Map opens on (the shared link). */
  initialCommunity?: string | null;
}) {
  const [focus, setFocus] = useState<string | null>(initialFocus);
  const [depth, setDepth] = useState(initialDepth);
  const [includeCandidates, setIncludeCandidates] = useState(initialCandidates);
  // The concept whose whole community the Map shows, instead of a neighbourhood.
  const [communityOf, setCommunityOf] = useState<string | null>(initialCommunity);
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const [communitySummary, setCommunitySummary] = useState<string | null>(null);
  const [data, setData] = useState<TraverseData>({ nodes: [], edges: [] });
  const [detail, setDetail] = useState<ConceptDetailType | null>(null);
  // A focus in the URL means a detail card is on its way from the first render.
  const [detailLoading, setDetailLoading] = useState(Boolean(initialFocus));
  const [error, setError] = useState<string | null>(null);
  const [policyUnavailable, setPolicyUnavailable] = useState(false);
  const [loading, setLoading] = useState(false);

  const [hoverId, setHoverId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(initialFocus);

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

  // Load the detail card for the selected concept.
  useEffect(() => {
    if (!selectedId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clears the detail card when the selection is cleared; no fetch to run
      setDetail(null);
      setDetailLoading(false);
      return;
    }
    let active = true;
    setDetailLoading(true);
    // A missing, forbidden or unreachable concept ends the wait too, so the
    // placeholder never outlives the request it stands in for.
    fetchDetail(selectedId)
      .then((d) => active && setDetail(d))
      .catch(() => active && setDetail(null))
      .finally(() => active && setDetailLoading(false));
    return () => {
      active = false;
    };
  }, [selectedId]);

  // The summary comes with the community read, not the detail payload. It is
  // best effort: a failed read just leaves the panel without one.
  const communityId = detail?.community?.id ?? null;
  useEffect(() => {
    if (!selectedId || !communityId) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clears a summary that belongs to the previous selection
      setCommunitySummary(null);
      return;
    }
    let active = true;
    fetchCommunity(selectedId)
      .then(({ community }) => active && setCommunitySummary(community?.summary ?? null))
      .catch(() => active && setCommunitySummary(null));
    return () => {
      active = false;
    };
  }, [selectedId, communityId]);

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

  // Focusing a concept (node click, search pick, or neighbour navigation) both
  // selects it (loads detail) and re-seeds the traversal around it.
  const focusConcept = useCallback((conceptId: string) => {
    setSelectedId(conceptId);
    setFocus(conceptId);
    setCommunityOf(null);
  }, []);

  // In a community view a click selects, so the view stays on the community.
  const onNodeClick = useCallback(
    (node: FgNode) => (communityOf ? setSelectedId(node.id) : focusConcept(node.id)),
    [communityOf, focusConcept],
  );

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
    <div className="flex flex-col gap-3 lg:flex-row">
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
          <Button
            size="sm"
            variant={includeCandidates ? "default" : "outline"}
            onClick={() => setIncludeCandidates((v) => !v)}
          >
            {includeCandidates ? "Candidates: on" : "Candidates: off"}
          </Button>
          {communityOf ? (
            <Button size="sm" variant="outline" onClick={() => setCommunityOf(null)}>
              Back to neighbourhood
            </Button>
          ) : null}
          {loading ? <span className="text-xs text-muted-foreground">Loading…</span> : null}
          {error ? <span className="text-xs text-danger-fg">{error}</span> : null}
          <div className="ml-auto">
            <ConceptSearch onSelect={focusConcept} />
          </div>
        </div>
        <CommunityLegend
          communities={data.communities ?? []}
          activeId={highlightId}
          onSelect={setHighlightId}
        />
        <div
          ref={containerRef}
          className="h-[560px] w-full overflow-hidden rounded-lg border bg-muted/20"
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
      </div>
      {detail && !policyUnavailable ? (
        <aside className="w-full shrink-0 lg:w-80">
          <ConceptDetail
            concept={detail}
            onNavigate={focusConcept}
            communitySummary={communitySummary}
            onShowCommunity={() => {
              setFocus(detail.concept_id);
              setCommunityOf(detail.concept_id);
            }}
          />
        </aside>
      ) : detailLoading ? (
        // Hold the card's column while it loads, from the first render when
        // the URL has a focus, so the map does not resize under the pointer
        // when the card arrives.
        <aside className="hidden shrink-0 lg:block lg:w-80" aria-hidden>
          <Skeleton className="h-64 w-full rounded-lg" />
        </aside>
      ) : null}
    </div>
  );
}
