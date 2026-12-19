"""Fetch the real sequences for the five demo targets. Run once per machine.

    uv run python apps/api/scripts/seed_demo.py

WHY THIS IS A SCRIPT AND NOT A FIXTURE
--------------------------------------
``data/demo/targets.json`` stores accessions, domain spans and PDB references -
facts that are short, checkable and stable. It does NOT store sequences, because
a 268-residue string typed or recalled by anybody (human or model) is unverifiable
by inspection and catastrophic if wrong: Boltz-2 would fold a plausible-looking
protein that is not the target, and nothing downstream would notice.

So sequences come from UniProt at seed time and are written to
``data/demo/sequences/<accession>.fasta``. Until this script runs, Tab 3 reports
``sequence_available: false`` and refuses live inference. A missing file is a
visible gap; a wrong sequence is an invisible one.

The script also validates each construct against the fixture:
  * the domain span must fit inside the full chain;
  * the trimmed construct must be <= 600 aa (the Boltz-2 guardrail);
  * every annotated pocket residue must match the residue the sequence actually
    has at that position - e.g. EGFR T790 must really be a threonine. A mismatch
    means the annotation is on the wrong numbering and is reported loudly.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "clients"))

from clients import UniProtClient  # noqa: E402

# One-letter codes, for checking annotations like "T790" against the sequence.
THREE_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}
RESIDUE_PATTERN = re.compile(r"^([A-Z])(\d+)$")


def _check_pocket_residues(
    sequence: str, residues: list[str]
) -> tuple[list[str], list[str]]:
    """Verify annotated pocket residues against the full-chain sequence."""
    confirmed: list[str] = []
    mismatched: list[str] = []

    for annotation in residues:
        match = RESIDUE_PATTERN.match(annotation)
        if not match:
            mismatched.append(f"{annotation} (unparseable)")
            continue
        letter, position = match.group(1), int(match.group(2))
        if position < 1 or position > len(sequence):
            mismatched.append(f"{annotation} (position outside the chain)")
            continue
        actual = sequence[position - 1]
        if actual == letter:
            confirmed.append(annotation)
        else:
            mismatched.append(f"{annotation} (chain has {actual}{position})")

    return confirmed, mismatched


async def seed(data_dir: Path, *, force: bool = False) -> int:
    targets_path = data_dir / "targets.json"
    payload = json.loads(targets_path.read_text(encoding="utf-8"))
    limit = int(payload.get("boltz_residue_limit", 600))

    sequences_dir = data_dir / "sequences"
    sequences_dir.mkdir(parents=True, exist_ok=True)

    problems: list[str] = []

    async with UniProtClient(timeout=60.0) as client:
        for target in payload["targets"]:
            accession = target["uniprot_accession"]
            out_path = sequences_dir / f"{accession}.fasta"

            if out_path.is_file() and not force:
                print(f"{target['target_id']:12s} {accession}  already present, skipping")
                continue

            try:
                entry = await client.get_by_accession(accession)
            except Exception as exc:  # network, 404, parse - all fatal for this target
                problems.append(f"{target['target_id']}: UniProt fetch failed ({exc})")
                print(f"{target['target_id']:12s} {accession}  FETCH FAILED: {exc}")
                continue

            sequence = entry.sequence
            start, end = target["residue_span"]

            if not sequence:
                problems.append(f"{target['target_id']}: UniProt returned an empty sequence")
                continue
            if end > len(sequence):
                problems.append(
                    f"{target['target_id']}: span {start}-{end} exceeds the chain "
                    f"({len(sequence)} aa) - fix residue_span in targets.json"
                )
                continue

            construct = sequence[start - 1 : end]
            if len(construct) > limit:
                problems.append(
                    f"{target['target_id']}: construct is {len(construct)} aa, over the "
                    f"{limit} aa guardrail"
                )
                continue

            confirmed, mismatched = _check_pocket_residues(
                sequence, list(target.get("binding_site_residues", []))
            )
            if mismatched:
                problems.append(
                    f"{target['target_id']}: pocket annotations do not match the sequence: "
                    + ", ".join(mismatched)
                )

            out_path.write_text(
                f">{accession} {entry.gene_name or ''} {entry.protein_name or ''}\n"
                + "\n".join(sequence[i : i + 60] for i in range(0, len(sequence), 60))
                + "\n",
                encoding="utf-8",
            )

            status = f"{len(confirmed)}/{len(confirmed) + len(mismatched)} pocket residues OK"
            if not confirmed and not mismatched:
                status = "no pocket annotation to check"
            print(
                f"{target['target_id']:12s} {accession}  chain {len(sequence)} aa, "
                f"construct {len(construct)} aa ({start}-{end}), {status}"
            )

    if problems:
        print("\nPROBLEMS - fix these before relying on live inference:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("\nAll five target sequences seeded and validated.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=REPO_ROOT / "data" / "demo")
    parser.add_argument("--force", action="store_true", help="Re-fetch sequences already on disk.")
    args = parser.parse_args()
    return asyncio.run(seed(args.data_dir, force=args.force))


if __name__ == "__main__":
    raise SystemExit(main())
