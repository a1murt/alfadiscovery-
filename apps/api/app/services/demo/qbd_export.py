"""Render a QbD plan as the .xlsx a lab technician actually runs from.

WHY A WORKBOOK AND NOT A CSV
The person who receives this does not read the screen it came from. They take it
to a bench, set a water bath, and write down what happened. So the sheet carries
the full condition for each run - every factor, not only the ones the optimiser
varied - plus empty columns for the measured result, and a second sheet stating
what the plan was held to. A CSV of predictions would lose all of that context
the moment it left the browser.

WHAT THE FILE IS NOT ALLOWED TO DO
It must not look more certain than the screen. Three rules follow:
  - predicted values are labelled "predicted" in the header, never bare numbers;
  - the sigma travels in its own column beside every prediction;
  - a run above the family's thermal ceiling is marked in the row itself, so the
    warning survives printing in black and white.
The provenance sheet repeats the surrogate's origin and the constraint note
verbatim, so a workbook separated from its screen still says where it came from.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ...schemas.demo import DataSource, QbDResponse

_HEADER_FILL = PatternFill("solid", fgColor="E8EDF3")
_RISK_FILL = PatternFill("solid", fgColor="FBE4E4")
_HEADER_FONT = Font(bold=True)

# The enum value is an identifier; this sheet is read by people. Same words as
# the provenance strip on the page.
_SOURCE_LABELS: dict[DataSource, str] = {
    DataSource.CURATED_DEMO: "Curated preloaded data",
    DataSource.CACHE: "Pre-computed cache",
    DataSource.LIVE_INFERENCE: "Live inference",
    DataSource.UNAVAILABLE: "No result available",
}

# (header, width). The measured columns are deliberately empty: the technician
# fills them in, and the same file comes back as the next round's data.
_RUN_COLUMNS: list[tuple[str, int]] = [
    ("Run", 6),
    ("Point ID", 16),
    ("Method", 22),
    ("Temperature (C)", 17),
    ("Time (min)", 12),
    ("Solvent", 14),
    ("Ethanol fraction", 17),
    ("Co-solvent (%)", 15),
    ("Solid:liquid ratio", 18),
    ("Pressure (bar)", 14),
    ("Ultrasound power (W)", 20),
    ("pH", 7),
    ("Particle size (mm)", 18),
    ("Predicted purity (%)", 20),
    ("Purity sigma", 13),
    ("Predicted yield (%)", 19),
    ("Yield sigma", 12),
    ("Predicted bioactive (mg/g)", 25),
    ("Bioactive sigma", 15),
    ("Above thermal ceiling", 21),
    ("MEASURED purity (%)", 20),
    ("MEASURED yield (%)", 19),
    ("MEASURED bioactive (mg/g)", 25),
    ("Operator notes", 32),
]


def _write_header(sheet, columns: list[tuple[str, int]]) -> None:
    for index, (title, width) in enumerate(columns, start=1):
        cell = sheet.cell(row=1, column=index, value=title)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"


def render_qbd_xlsx(response: QbDResponse, *, plant_family: str) -> bytes:
    """Serialise a QbD plan to .xlsx bytes."""
    book = Workbook()

    runs = book.active
    runs.title = "Proposed runs"
    _write_header(runs, _RUN_COLUMNS)

    ceiling = response.design_space.thermal_ceiling_c
    for row_index, point in enumerate(response.next_experiments, start=1):
        condition = point.condition
        predicted = point.predicted
        uncertainty = point.uncertainty
        over_ceiling = condition.temperature_c > ceiling

        values = [
            row_index,
            point.point_id,
            condition.method.value,
            round(condition.temperature_c, 1),
            round(condition.time_min, 0),
            condition.solvent,
            round(condition.ethanol_fraction, 3),
            round(condition.co_solvent_pct, 2),
            round(condition.solid_liquid_ratio, 1),
            round(condition.pressure_bar, 1),
            round(condition.ultrasound_power_w, 0),
            round(condition.ph, 2),
            round(condition.particle_size_mm, 2),
            round(predicted.purity_pct, 2),
            round(uncertainty.purity_sigma, 2) if uncertainty else None,
            round(predicted.yield_pct, 2),
            round(uncertainty.yield_sigma, 2) if uncertainty else None,
            round(predicted.bioactive_mg_per_g, 3),
            round(uncertainty.bioactive_sigma, 3) if uncertainty else None,
            "YES" if over_ceiling else "no",
            None,
            None,
            None,
            None,
        ]
        for column_index, value in enumerate(values, start=1):
            cell = runs.cell(row=row_index + 1, column=column_index, value=value)
            if over_ceiling:
                cell.fill = _RISK_FILL

    # Sheet 2 - what the plan was held to, and where the numbers came from.
    about = book.create_sheet("Provenance")
    about.column_dimensions["A"].width = 34
    about.column_dimensions["B"].width = 96
    about["B1"].alignment = Alignment(wrap_text=True, vertical="top")

    design = response.design_space
    facts: list[tuple[str, object]] = [
        ("Plant family", plant_family),
        ("Generated (UTC)", datetime.now(UTC).strftime("%Y-%m-%d %H:%M")),
        ("Request id", response.request_id),
        ("Purity specification (%)", design.purity_specification_pct),
        ("Thermal ceiling (C)", ceiling),
        ("Observed runs behind the model", response.observed_runs),
        ("Proposed runs", len(response.next_experiments)),
        ("Temperature window (C)", f"{design.temperature_c[0]} - {design.temperature_c[1]}"),
        ("Time window (min)", f"{design.time_min[0]} - {design.time_min[1]}"),
        (
            "Ethanol window",
            f"{design.ethanol_fraction[0]} - {design.ethanol_fraction[1]}",
        ),
        ("Constraint note", design.constraint_note),
        ("Data source", _SOURCE_LABELS[response.meta.data_source]),
        ("Compute backend", response.meta.backend.value),
    ]
    for row_index, (label, value) in enumerate(facts, start=1):
        about.cell(row=row_index, column=1, value=label).font = _HEADER_FONT
        cell = about.cell(row=row_index, column=2, value=value)
        cell.alignment = Alignment(wrap_text=True, vertical="top")

    start = len(facts) + 2
    about.cell(row=start, column=1, value="Notes").font = _HEADER_FONT
    for offset, note in enumerate(response.meta.notes):
        cell = about.cell(row=start + offset, column=2, value=note)
        cell.alignment = Alignment(wrap_text=True, vertical="top")

    # Sheet 3 - the drivers, so the chemist can argue with the model.
    drivers = book.create_sheet("Drivers")
    _write_header(
        drivers,
        [("Response", 22), ("Factor", 26), ("Mean |SHAP|", 14), ("Direction", 14)],
    )
    for row_index, driver in enumerate(response.shap_drivers, start=2):
        drivers.cell(row=row_index, column=1, value=driver.response)
        drivers.cell(row=row_index, column=2, value=driver.feature)
        drivers.cell(row=row_index, column=3, value=round(driver.mean_abs_shap, 4))
        drivers.cell(row=row_index, column=4, value=driver.direction)

    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
