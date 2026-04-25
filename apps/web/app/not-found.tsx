import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <section className="mx-auto flex max-w-2xl flex-col items-center px-4 py-24 text-center">
      <h1 className="text-3xl font-semibold tracking-tight">404 — Not found</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        We couldn&apos;t find that page.
      </p>
      <Button asChild className="mt-6">
        <Link href="/">Back to search</Link>
      </Button>
    </section>
  );
}
