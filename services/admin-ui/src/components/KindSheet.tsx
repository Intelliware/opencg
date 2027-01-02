"use client";

import { ListTree } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";

export interface KindSheetProps {
  /** The selected kind's name, "Unkinded", or "All kinds". */
  label: string;
  /** The kind tree. */
  children: ReactNode;
}

/**
 * Below 768 px the kind tree doesn't fit beside the list: it collapses into a
 * "Kind: <name>" button that opens it in a sheet (design D2). From 768 px up,
 * the page shows the tree itself and this is hidden.
 */
export function KindSheet({ label, children }: KindSheetProps) {
  return (
    <div className="mb-3 md:hidden">
      <Sheet>
        <SheetTrigger asChild>
          <Button variant="outline" size="sm" className="max-w-full justify-start">
            <ListTree className="h-4 w-4 shrink-0" aria-hidden />
            <span className="truncate">Kind: {label}</span>
          </Button>
        </SheetTrigger>
        <SheetContent side="left" className="overflow-y-auto">
          <SheetTitle>Kinds</SheetTitle>
          <SheetDescription className="mb-3">Choose a kind to list its concepts.</SheetDescription>
          {children}
        </SheetContent>
      </Sheet>
    </div>
  );
}
