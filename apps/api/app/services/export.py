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


def render_pdf_report(
    *,
    target_label: str,
    structure_id: str | None,
    rows: Iterable[ResultRow],
    top_n: int = 10,
) -> bytes:
    """Render a PDF report with target metadata + top-N compounds and 2D images.

    Uses ReportLab so we don't take the heavy WeasyPrint/Cairo dependency on
    the API container. RDKit's ``Draw.MolToImage`` is used for 2D structure
    rendering; the PNG bytes are embedded inline. We render the first
    ``top_n`` rows in the order returned by ``fetch_results``.
    """
    import io as _io

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Image,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    rows_list = list(rows)[:top_n]

    buf = _io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=LETTER,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=f"dockbench report — {target_label}",
    )
    styles = getSampleStyleSheet()
    story: list = [
        Paragraph(f"<b>dockbench virtual screen</b>", styles["Title"]),
        Paragraph(f"Target: {target_label}", styles["Heading2"]),
    ]
    if structure_id:
        story.append(Paragraph(f"Structure: <font face='Courier'>{structure_id}</font>", styles["Normal"]))
    story.append(Spacer(1, 0.2 * inch))

    table_data: list[list] = [[
        "Rank",
        "ChEMBL ID",
        "2D",
        "MW",
        "QED",
        "GNINA pKd",
        "IC50 (nM)",
    ]]
    for i, row in enumerate(rows_list, start=1):
        img_flowable = _render_smiles_png(row.compound.canonical_smiles)
        table_data.append(
            [
                str(i),
                row.compound.chembl_id,
                img_flowable,
                _fmt(row.compound.mw),
                _fmt(row.compound.qed),
                _fmt(row.top_pose.gnina_cnn_affinity),
                _fmt(row.compound.known_ic50_nm),
            ]
        )

    table = Table(
        table_data,
        colWidths=[
            0.5 * inch,
            1.1 * inch,
            1.4 * inch,
            0.7 * inch,
            0.7 * inch,
            0.9 * inch,
            0.9 * inch,
        ],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f5f5f5")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("FONTNAME", (1, 1), (1, -1), "Courier"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafafa")]),
            ]
        )
    )
    story.append(table)

    doc.build(story)
    return buf.getvalue()


def _render_smiles_png(smiles: str, size: int = 120):
    """Render a SMILES string to a small PNG flowable for the PDF.

    Returns a ReportLab ``Image`` flowable on success or a placeholder
    ``Paragraph`` if RDKit can't parse the SMILES.
    """
    import io as _io

    try:
        from rdkit import Chem
        from rdkit.Chem import Draw  # noqa: F401 — provides MolToImage
    except ImportError:
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph

        return Paragraph(smiles[:30] + "…", getSampleStyleSheet()["Normal"])

    from reportlab.platypus import Image, Paragraph
    from reportlab.lib.styles import getSampleStyleSheet

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return Paragraph(smiles[:30] + "…", getSampleStyleSheet()["Normal"])
    img = Draw.MolToImage(mol, size=(size, size))
    bio = _io.BytesIO()
    img.save(bio, format="PNG")
    bio.seek(0)
    return Image(bio, width=1.2 * 72, height=1.2 * 72)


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
