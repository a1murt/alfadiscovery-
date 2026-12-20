import { TargetSearch } from "@/components/target-search";

export default function Home() {
  return (
    <section className="mx-auto flex w-full max-w-5xl flex-col items-center px-4 py-20">
      <div className="text-center">
        <h1 className="text-balance text-5xl font-bold tracking-tight sm:text-6xl">
          Virtual screen any protein target
        </h1>
        <p className="mx-auto mt-4 max-w-xl text-balance text-muted-foreground">
          Type a UniProt accession or gene name. dockbench fetches the structure
          and known actives, runs DiffDock-L, and rescores with GNINA — ranked
          candidates in minutes.
        </p>
      </div>
      <div className="mt-10 w-full">
        <TargetSearch />
      </div>
      <div className="mt-12 space-y-3">
        <p className="text-center text-xs uppercase tracking-wide text-muted-foreground">
          Try a disease
        </p>
        <div className="grid gap-3 text-sm text-muted-foreground sm:grid-cols-3">
          <DiseaseCard
            efoId="MONDO_0005083"
            name="Psoriasis"
            desc="Autoimmune skin disease"
          />
          <DiseaseCard
            efoId="MONDO_0005233"
            name="Non-small-cell lung cancer"
            desc="Solid tumour, EGFR-driven"
          />
          <DiseaseCard
            efoId="MONDO_0004979"
            name="Asthma"
            desc="Chronic airway inflammation"
          />
        </div>
        <p className="pt-4 text-center text-xs uppercase tracking-wide text-muted-foreground">
          …or jump straight to a target
        </p>
        <div className="grid gap-3 text-sm text-muted-foreground sm:grid-cols-3">
          <TargetCard accession="P00533" gene="EGFR" desc="Kinase, lung cancer" />
          <TargetCard accession="P15056" gene="BRAF" desc="Kinase, melanoma" />
          <TargetCard
            accession="P29274"
            gene="ADORA2A"
            desc="GPCR, neuroinflammation"
          />
        </div>
      </div>
    </section>
  );
}

function TargetCard({
  accession,
  gene,
  desc,
}: {
  accession: string;
  gene: string;
  desc: string;
}) {
  return (
    <a
      href={`/targets/${accession}`}
      className="rounded-lg border bg-card p-4 transition-colors hover:bg-accent"
    >
      <div className="flex items-baseline justify-between">
        <span className="font-mono text-sm font-semibold">{accession}</span>
        <span className="rounded bg-muted px-1.5 py-0.5 text-xs font-medium text-foreground">
          {gene}
        </span>
      </div>
      <p className="mt-1 text-xs">{desc}</p>
    </a>
  );
}

function DiseaseCard({
  efoId,
  name,
  desc,
}: {
  efoId: string;
  name: string;
  desc: string;
}) {
  return (
    <a
      href={`/diseases/${efoId}`}
      className="rounded-lg border bg-card p-4 transition-colors hover:bg-accent"
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium text-foreground">{name}</span>
        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] text-foreground">
          {efoId}
        </span>
      </div>
      <p className="mt-1 text-xs">{desc}</p>
    </a>
  );
}
