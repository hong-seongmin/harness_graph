import type { Metadata } from "next";

import "@/app/globals.css";
import { AppShell } from "@/components/domain/AppShell";
import { Providers } from "@/app/providers";

export const metadata: Metadata = {
  title: "harnessGraph",
  description: "Evidence-backed architecture analysis for AI coding agent harness repositories."
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <Providers>
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
