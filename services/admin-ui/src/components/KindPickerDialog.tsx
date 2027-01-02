"use client";

import type { ConceptKind } from "@opencg/shared";
import { Command as Cmdk } from "cmdk";
import { Search } from "lucide-react";
import { useMemo } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { flattenKindTree, kindAndDescendants, kindTree } from "@/lib/ontology";
import { cn } from "@/lib/utils";

/** Confirmed kinds first in tree order, then candidates; tombstoned kinds are never listed. */
export function pickableKinds(kinds: readonly ConceptKind[], excludeKindId?: string): ConceptKind[] {
  const excluded = excludeKindId ? kindAndDescendants(kinds, excludeKindId) : new Set<string>();
  const ordered = flattenKindTree(kindTree(kinds)).filter((k) => !excluded.has(k.kind_id));
  return [...ordered.filter((k) => k.state === "confirmed"), ...ordered.filter((k) => k.state !== "confirmed")];
}

const NONE_VALUE = "__none__";

export interface KindListProps {
  kinds: readonly ConceptKind[];
  /** Excludes this kind and all its descendants. */
  excludeKindId?: string;
  allowNone?: boolean;
  noneLabel?: string;
  currentKindId?: string | null;
  /** Text marking currentKindId. */
  currentLabel?: string;
  /** Names the search field. */
  label?: string;
  /** Focus the search field on mount (default true). */
  autoFocus?: boolean;
  onPick: (kindId: string | null) => void;
}

/** A search field and list over the kinds it holds; filtering never makes a request. */
export function KindList({
  kinds,
  excludeKindId,
  allowNone = false,
  noneLabel = "No kind",
  currentKindId,
  currentLabel = "Current",
  label = "Find a kind",
  autoFocus = true,
  onPick,
}: KindListProps) {
  const items = useMemo(() => pickableKinds(kinds, excludeKindId), [kinds, excludeKindId]);
  return (
    <Cmdk
      label={label}
      loop
      vimBindings={false}
      className="flex flex-col rounded-md border"
      filter={(value, search, keywords) => {
        const text = (keywords ?? [value]).join(" ").toLowerCase();
        return text.includes(search.trim().toLowerCase()) ? 1 : 0;
      }}
    >
      <div className="flex items-center gap-2 border-b px-3">
        <Search className="h-4 w-4 shrink-0 text-fg-muted" aria-hidden />
        <Cmdk.Input
          autoFocus={autoFocus}
          aria-label={label}
          placeholder="Search kinds…"
          className="h-10 flex-1 bg-transparent text-sm outline-none placeholder:text-fg-muted"
        />
      </div>
      {/* Outside the list: an empty listbox with a text child fails axe's required-children rule. */}
      <Cmdk.Empty className="px-3 py-3 text-sm text-fg-muted">No kinds to show</Cmdk.Empty>
      <Cmdk.List className="max-h-64 overflow-y-auto overscroll-contain p-1">
        {allowNone ? (
          <KindItem value={NONE_VALUE} keywords={[noneLabel]} onSelect={() => onPick(null)}>
            <span className="flex-1">{noneLabel}</span>
            {currentKindId == null ? <span className="text-xs text-fg-muted">{currentLabel}</span> : null}
          </KindItem>
        ) : null}
        {items.map((kind) => (
          <KindItem
            key={kind.kind_id}
            value={kind.kind_id}
            keywords={[kind.name, ...kind.aliases]}
            onSelect={() => onPick(kind.kind_id)}
          >
            <span className="min-w-0 flex-1 break-words">{kind.name}</span>
            {kind.state === "candidate" ? (
              <span className="rounded border px-1.5 text-xs font-medium text-warning-fg">Candidate</span>
            ) : null}
            {kind.kind_id === currentKindId ? <span className="text-xs text-fg-muted">{currentLabel}</span> : null}
          </KindItem>
        ))}
      </Cmdk.List>
    </Cmdk>
  );
}

function KindItem({
  value,
  keywords,
  onSelect,
  children,
}: {
  value: string;
  keywords: string[];
  onSelect: () => void;
  children: React.ReactNode;
}) {
  return (
    <Cmdk.Item
      value={value}
      keywords={keywords}
      onSelect={onSelect}
      className={cn(
        "flex min-h-8 cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm",
        "data-[selected=true]:bg-accent data-[selected=true]:text-foreground data-[selected=true]:ring-2 data-[selected=true]:ring-inset data-[selected=true]:ring-ring",
      )}
    >
      {children}
    </Cmdk.Item>
  );
}

export interface KindPickerDialogProps extends Omit<KindListProps, "onPick" | "label"> {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  onPick: (kindId: string | null) => void;
}

/** Pick a kind (or none) from the kinds the caller holds. */
export function KindPickerDialog({ open, onOpenChange, title, description, onPick, ...list }: KindPickerDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <KindList {...list} onPick={onPick} />
      </DialogContent>
    </Dialog>
  );
}
