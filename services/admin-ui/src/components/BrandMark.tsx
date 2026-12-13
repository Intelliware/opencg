import { cn } from "@/lib/utils";

export interface BrandMarkProps {
  /** The rendered size in pixels. Set on the image too, so it reserves its box. */
  size?: number;
  className?: string;
}

/**
 * The openCG mark. The artwork is white, so its tile stays dark in both themes:
 * `--overlay` is the one surface token that is near-black either way.
 *
 * `public/brand/` is exempt from the access gate (`src/proxy.ts`), so this loads
 * on the sign-in page as well.
 */
export function BrandMark({ size = 28, className }: BrandMarkProps) {
  return (
    <span
      className={cn("inline-flex shrink-0 items-center justify-center rounded-md bg-surface-overlay", className)}
      style={{ width: size, height: size }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- a 4 kB local PNG at a fixed size: the optimiser would add a round trip and gain nothing */}
      <img
        src="/brand/opencg-mark-white.png"
        alt=""
        width={size - 8}
        height={size - 8}
        className="block"
        style={{ width: size - 8, height: size - 8 }}
      />
    </span>
  );
}
