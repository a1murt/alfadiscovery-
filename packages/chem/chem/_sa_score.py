"""Synthetic Accessibility (SA) score wrapper around RDKit's bundled sascorer.

Ertl & Schuffenhauer, J. Cheminform. 2009. The implementation lives under
``rdkit/Contrib/SA_Score/sascorer.py`` and is shipped with the rdkit wheel —
we add it to ``sys.path`` lazily and cache the import.
"""

from __future__ import annotations

import os
import sys
import threading
from functools import lru_cache

import rdkit
from rdkit.Chem import Mol

_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load() -> object:
    contrib = os.path.join(os.path.dirname(rdkit.__file__), "Contrib", "SA_Score")
    with _lock:
        if contrib not in sys.path:
            sys.path.insert(0, contrib)
        import sascorer  # type: ignore[import-not-found]
    return sascorer


def sa_score(mol: Mol) -> float:
    """Return Ertl/Schuffenhauer SA score in [1, 10] (lower = easier to make)."""
    sascorer = _load()
    return float(sascorer.calculateScore(mol))  # type: ignore[attr-defined]
