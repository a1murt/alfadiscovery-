import { ScreenHistory } from "./screen-history";

export default function ScreensPage() {
  return (
    <section className="mx-auto w-full max-w-5xl px-4 py-8">
      <h1 className="text-2xl font-semibold tracking-tight">Screen history</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Past virtual screens you&apos;ve run on this instance.
      </p>
      <div className="mt-6">
        <ScreenHistory />
      </div>
    </section>
  );
}
