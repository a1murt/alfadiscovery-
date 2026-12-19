"""Services behind the ALFA DISCOVERY v1 interactive demo (`/v1/demo/*`).

Layout:
  ``chemistry``     deterministic CPU chemistry (formulas, adducts, PAINS, descriptors)
  ``fixtures``      load + validate the preloaded dossiers, targets and Task-5 matrices
  ``metabolomics``  Tab 1 - dereplication of a crude-extract peak table
  ``admet``         Tab 2 - safety gate, applicability domain, verdict
  ``qbd``           Tab 4 - response surface, Pareto frontier, next experiments
  ``providers``     Tab 3 - swappable Boltz-2 backends (NVIDIA NIM / local MIT boltz)
"""

from __future__ import annotations

from .chemistry import ChemistryError
from .fixtures import DemoBundle, FixtureError, load_bundle, load_qbd_matrix

__all__ = [
    "ChemistryError",
    "DemoBundle",
    "FixtureError",
    "load_bundle",
    "load_qbd_matrix",
]
