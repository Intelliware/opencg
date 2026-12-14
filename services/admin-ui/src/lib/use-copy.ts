"use client";

import { useEffect, useState } from "react";

/** Copy text to the clipboard; `copied` is true for two seconds after a copy. */
export function useCopy(text: string): { copied: boolean; copy: () => Promise<void> } {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // The clipboard can be refused (an insecure origin, a denied permission);
      // the text is on screen to select by hand.
    }
  };

  return { copied, copy };
}
