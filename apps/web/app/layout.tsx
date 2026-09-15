import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";
import { Providers } from "@/components/providers";

export const metadata: Metadata = {
  title: "dockbench",
  description: "AI-assisted drug discovery platform",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen bg-background font-sans antialiased">
        <Providers>
          <div className="flex min-h-screen flex-col">
            <header className="border-b bg-background/80 backdrop-blur">
              <div className="mx-auto flex h-14 w-full max-w-7xl items-center justify-between px-4">
                <Link href="/" className="text-lg font-semibold tracking-tight">
                  dockbench
                </Link>
                <nav className="flex items-center gap-4 text-sm text-muted-foreground">
                  {process.env.NEXT_PUBLIC_PHYTOPHARM_URL && (
                    <Link href="/phytopharm" className="hover:text-foreground">
                      Phytopharm
                    </Link>
                  )}
                  <Link href="/screens" className="hover:text-foreground">
                    History
                  </Link>
                </nav>
              </div>
            </header>
            <main className="flex-1">{children}</main>
            <footer className="border-t bg-muted/20 py-6 text-center text-xs text-muted-foreground">
              Open-source SBDD pipeline · UniProt · RCSB · ChEMBL · DiffDock-L · GNINA
            </footer>
          </div>
        </Providers>
      </body>
    </html>
  );
}
