import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import type { TargetDetail } from "@/lib/schemas";

export function TargetInfoCard({ target }: { target: TargetDetail }) {
  return (
    <Card>
      <CardHeader>
        <div className="flex items-baseline justify-between gap-2">
          <CardTitle className="text-2xl">
            {target.gene_name ?? target.protein_name ?? target.uniprot_accession}
          </CardTitle>
          <span className="font-mono text-sm text-muted-foreground">
            {target.uniprot_accession}
          </span>
        </div>
        {target.protein_name && target.protein_name !== target.gene_name && (
          <p className="text-sm text-muted-foreground">{target.protein_name}</p>
        )}
        {target.organism && (
          <p className="text-xs italic text-muted-foreground">
            {target.organism}
            {target.sequence_length ? ` · ${target.sequence_length} aa` : null}
          </p>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {target.function_text && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Function
            </h3>
            <p className="text-sm leading-relaxed">{target.function_text}</p>
          </section>
        )}
        {target.diseases.length > 0 && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Disease associations
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {target.diseases.map((d) => (
                <Badge key={d} variant="secondary">
                  {d}
                </Badge>
              ))}
            </div>
          </section>
        )}
        {target.pfam_domains.length > 0 && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Pfam domains
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {target.pfam_domains.map((d) => (
                <Badge key={d} variant="outline">
                  {d}
                </Badge>
              ))}
            </div>
          </section>
        )}
        {target.chembl_target_id && (
          <section>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              ChEMBL
            </h3>
            <a
              href={`https://www.ebi.ac.uk/chembl/target_report_card/${target.chembl_target_id}`}
              target="_blank"
              rel="noreferrer"
              className="font-mono text-sm text-primary underline-offset-4 hover:underline"
            >
              {target.chembl_target_id} ↗
            </a>
          </section>
        )}
      </CardContent>
    </Card>
  );
}
