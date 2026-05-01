import { DiseaseTargetsView } from "./disease-targets-view";

export default async function DiseasePage({
  params,
}: {
  params: Promise<{ efoId: string }>;
}) {
  const { efoId } = await params;
  return (
    <section className="mx-auto w-full max-w-5xl px-4 py-8">
      <DiseaseTargetsView efoId={efoId.toUpperCase()} />
    </section>
  );
}
