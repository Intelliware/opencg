"use client";

import { Search } from "lucide-react";

import { Kbd } from "@/components/Kbd";
import { Button } from "@/components/ui/button";
import { useShell } from "@/lib/shell-context";

/** Opens the shell's command palette from inside a page, such as the not-found page. */
export function OpenPaletteButton() {
  const { openPalette } = useShell();
  return (
    <Button type="button" variant="outline" onClick={openPalette}>
      <Search className="h-4 w-4" aria-hidden />
      Search or jump to…
      <Kbd keys="mod+k" aria-hidden />
    </Button>
  );
}
