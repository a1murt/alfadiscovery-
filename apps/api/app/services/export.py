"""Render a finished screen's results into CSV / SDF / multi-model PDB.

CSV: one row per compound (top pose only), drug-likeness columns inline.
SDF: concatenated SDF per pose, with metadata stamped as SDF properties.
PDB: receptor + top-1 pose per compound as separate MODELs in one PDB.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

from ..schemas.screens import ResultRow

CSV_HEADERS = [
    "rank",
    "chembl_id",
    "canonical_smiles",
    "mw",
    "qed",
    "sa_score",
    "lipinski_pass",
    "pains_flags",
    "diffdock_confidence",
    "gnina_cnn_affinity",
    "gnina_cnn_score",
    "known_ic50_nm",
    "known_source",
    "pose_sdf_ref",
]


def render_csv(rows: Iterable[ResultRow]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADERS)
    for i, row in enumerate(rows, start=1):
        c = row.compound
        p = row.top_pose
        writer.writerow(
            [
                i,
                c.chembl_id,
                c.canonical_smiles,
                c.mw,
                c.qed,
                c.sa_score,
                c.lipinski_pass,
                "|".join(c.pains_flags),
                p.diffdock_confidence,
                p.gnina_cnn_affinity,
                p.gnina_cnn_score,
                c.known_ic50_nm,
                c.known_source,
                p.pose_sdf_ref,
            ]
        )
    return buf.getvalue()


def render_sdf(rows: Iterable[ResultRow]) -> str:
    """Concatenated SDF. Each block ends with the standard ``$$$$`` delimiter
    so RDKit / Open Babel / Chimera all stream it correctly. Metadata is
    appended as ``> <KEY>`` properties before the delimiter."""
    out = io.StringIO()
    for i, row in enumerate(rows, start=1):
        sdf = row.top_pose.pose_sdf
        if sdf is None:
            # Without inline SDF we can't emit a useful block; skip rather than
            # produce a malformed entry.
            continue
        # Strip any trailing $$$$ to control where metadata lands.
        body = sdf.rstrip()
        if body.endswith("$$$$"):
            body = body[: -len("$$$$")].rstrip()
        out.write(body)
        out.write("\n")
        for key, value in _sdf_props(i, row).items():
            out.write(f">  <{key}>\n{value}\n\n")
        out.write("$$$$\n")
    return out.getvalue()


def _sdf_props(rank: int, row: ResultRow) -> dict[str, str]:
    p = row.top_pose
    c = row.compound
    return {
        "RANK": str(rank),
        "CHEMBL_ID": c.chembl_id,
        "SMILES": c.canonical_smiles,
        "MW": _fmt(c.mw),
        "QED": _fmt(c.qed),
        "SA_SCORE": _fmt(c.sa_score),
        "DIFFDOCK_CONFIDENCE": _fmt(p.diffdock_confidence),
        "GNINA_CNN_AFFINITY": _fmt(p.gnina_cnn_affinity),
        "GNINA_CNN_SCORE": _fmt(p.gnina_cnn_score),
        "KNOWN_IC50_NM": _fmt(c.known_ic50_nm),
        "KNOWN_SOURCE": c.known_source or "",
    }


def _fmt(v: float | None) -> str:
    return "" if v is None else f"{v}"


def render_pdb(receptor_pdb: str, rows: Iterable[ResultRow]) -> str:
    """Receptor (MODEL 1) + each top pose (MODEL 2..N) as a multi-model PDB.

    Each pose is converted from SDF → PDB-style HETATM rows. We embed the
    conversion via RDKit so we don't take a hard runtime dep on Open Babel
    inside the API container.
    """
    from rdkit import Chem  # local import — keeps module-import cheap

    out = io.StringIO()
    # MODEL 1 = receptor.
    out.write("MODEL        1\n")
    out.write(receptor_pdb.rstrip("\n") + "\n")
    out.write("ENDMDL\n")

    model_idx = 1
    for row in rows:
        sdf = row.top_pose.pose_sdf
        if sdf is None:
            continue
        mol = Chem.MolFromMolBlock(sdf, removeHs=False)
        if mol is None:
            continue
        model_idx += 1
        out.write(f"MODEL     {model_idx:>4d}\n")
        # Tag the model with the compound id in a comment line so chimera/pymol
        # users can identify which pose corresponds to which compound.
        out.write(
            f"REMARK 999 COMPOUND={row.compound.chembl_id} "
            f"RANK={row.top_pose.rank} "
            f"GNINA_AFF={row.top_pose.gnina_cnn_affinity}\n"
        )
        out.write(Chem.MolToPDBBlock(mol).rstrip("\n") + "\n")
        out.write("ENDMDL\n")
    out.write("END\n")
    return out.getvalue()
