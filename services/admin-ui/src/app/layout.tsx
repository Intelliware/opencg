import type { Metadata } from "next";
import { cookies } from "next/headers";
import localFont from "next/font/local";
import { connection } from "next/server";
import type { ReactNode } from "react";
import "./globals.css";

import { AppShell } from "@/components/AppShell";
import { ThemeProvider } from "@/components/ThemeProvider";
import { Toaster } from "@/components/ui/sonner";
import { authMode } from "@/lib/auth/config";
import { currentSession } from "@/lib/auth/request";
import { PLATFORM_SCRIPT } from "@/lib/platform";
import { SIDEBAR_COOKIE, isCollapsedCookie } from "@/lib/shell";

// Self-hosted so the image builds with no network. Fontsource splits Latin and
// Latin Extended by unicode-range, which next/font/local cannot express per
// source, so only the Latin file is loaded; other scripts use the fallback.
const inter = localFont({
  src: "../../node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2",
  weight: "100 900",
  style: "normal",
  display: "swap",
  variable: "--font-sans",
});

export const metadata: Metadata = {
  // Each page names itself; the template adds the product: "Queries · openCG".
  title: { default: "openCG", template: "%s · openCG" },
  description: "Inspect queries, audits, and provider health.",
  icons: { icon: "/opencg-logo.png" },
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  // The auth mode is a runtime setting: never bake it into a prerendered page.
  await connection();
  const open = authMode() === "none";
  const session = open ? null : await currentSession();
  // Only display fields cross to the client; tokens stay on the server.
  const user = session ? { principal: session.principal, roles: session.roles, tenant: session.tenant } : null;
  // Read on the server so the first paint already has the right width: a
  // localStorage read would happen after hydration and mismatch the markup.
  const collapsed = isCollapsedCookie((await cookies()).get(SIDEBAR_COOKIE)?.value);
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head>
        {/* Sets data-platform on <html> before hydration, so a shortcut hint
            shows ⌘ or Ctrl without React rendering different text. */}
        <script dangerouslySetInnerHTML={{ __html: PLATFORM_SCRIPT }} />
      </head>
      <body>
        <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
          <AppShell user={user} open={open} initialCollapsed={collapsed}>
            {children}
          </AppShell>
          <Toaster />
        </ThemeProvider>
      </body>
    </html>
  );
}
