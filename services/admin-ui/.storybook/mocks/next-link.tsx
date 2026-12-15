import type { AnchorHTMLAttributes, ReactNode } from "react";

// Storybook stub for next/link: render as a regular <a>. We don't exercise
// Next's prefetching behaviour in component stories.
interface LinkProps extends AnchorHTMLAttributes<HTMLAnchorElement> {
  href: string;
  children: ReactNode;
  prefetch?: boolean | null;
  replace?: boolean;
  scroll?: boolean;
}

// next/link's own props: passed to <a>, React warns they are not attributes.
const NEXT_ONLY = new Set(["prefetch", "replace", "scroll"]);

export default function Link({ href, children, ...props }: LinkProps) {
  const rest = Object.fromEntries(Object.entries(props).filter(([key]) => !NEXT_ONLY.has(key)));
  return (
    <a href={href} {...rest}>
      {children}
    </a>
  );
}
