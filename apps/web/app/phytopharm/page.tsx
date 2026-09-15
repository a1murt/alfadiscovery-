// Phytopharm — plant-first sibling pipeline embedded as an iframe.
//
// The Phytopharm stack lives in a separate docker-compose project
// (phytopharm-web) on the same host. Its public URL is published via
// cloudflared Quick Tunnel and injected at build time via
// NEXT_PUBLIC_PHYTOPHARM_URL. Empty -> we render a hint instead of a
// broken iframe (the nav link is also hidden — see layout.tsx).

export const dynamic = "force-static";

export default function PhytopharmPage() {
  const url = process.env.NEXT_PUBLIC_PHYTOPHARM_URL ?? "";

  if (!url) {
    return (
      <section className="mx-auto w-full max-w-3xl px-4 py-20 text-center">
        <h1 className="text-3xl font-semibold tracking-tight">Phytopharm</h1>
        <p className="mt-4 text-muted-foreground">
          Phytopharm URL is not configured. Set{" "}
          <code className="rounded bg-muted px-1.5 py-0.5 text-xs">
            NEXT_PUBLIC_PHYTOPHARM_URL
          </code>{" "}
          at build time to embed the plant-first pipeline here.
        </p>
      </section>
    );
  }

  return (
    <section className="mx-auto flex w-full max-w-7xl flex-col gap-3 px-4 py-6">
      <div className="flex items-baseline justify-between text-xs text-muted-foreground">
        <span>
          Phytopharm — plant -&gt; natural compounds -&gt; cancer targets -&gt; docking -&gt; ranked
          candidates
        </span>
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="hover:text-foreground"
        >
          ↗ open in new tab
        </a>
      </div>
      <iframe
        title="phytopharm"
        src={url}
        className="h-[calc(100vh-180px)] w-full rounded-md border bg-background"
      />
    </section>
  );
}
