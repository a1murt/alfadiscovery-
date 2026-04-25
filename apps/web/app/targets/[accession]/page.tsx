import { TargetDetailView } from "./target-detail-view";

export default async function TargetPage({
  params,
}: {
  params: Promise<{ accession: string }>;
}) {
  const { accession } = await params;
  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-8">
      <TargetDetailView accession={accession.toUpperCase()} />
    </section>
  );
}
