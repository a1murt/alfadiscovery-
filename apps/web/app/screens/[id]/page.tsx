import { ScreenView } from "./screen-view";

export default async function ScreenPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <section className="mx-auto w-full max-w-7xl px-4 py-6">
      <ScreenView screenId={id} />
    </section>
  );
}
