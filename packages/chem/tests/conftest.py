"""Shared test fixtures for the chem package."""

from __future__ import annotations

import textwrap

import pytest

# A few well-characterised SMILES we reuse across tests.
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
GEFITINIB = "COc1cc2ncnc(Nc3ccc(F)c(Cl)c3)c2cc1OCCCN1CCOCC1"  # CHEMBL939
# A confirmed PAINS hit in RDKit's catalog: 1,4-naphthoquinone (quinone_A pattern).
PAINS_QUINONE = "O=C1C=CC(=O)c2ccccc21"
# Rhodanine scaffold — also a confirmed PAINS pattern (ene_rhod_A).
PAINS_RHODANINE = "O=C1NC(=S)SC1=Cc1ccccc1"
# Erythromycin A — MW ~733, fails classical Ro5.
ERYTHROMYCIN = (
    "CC[C@@H]1OC(=O)[C@H](C)[C@@H](O[C@H]2C[C@@](C)(OC)[C@@H](O)[C@H](C)O2)"
    "[C@H](C)[C@@H](O[C@@H]2O[C@H](C)C[C@@H]([C@H]2O)N(C)C)[C@](C)(O)C[C@@H](C)"
    "C(=O)[C@H](C)[C@@H](O)[C@]1(C)O"
)


@pytest.fixture(scope="session")
def tiny_protein_pdb() -> bytes:
    """A 3-residue Gly-Ala-Gly fragment plus a single waters and a fake ATP HETATM.

    The coords are made up but valid PDB; just enough to exercise cleanup,
    chain selection and Meeko's polymer pipeline against a *standard* residue
    set without needing network access.
    """
    return textwrap.dedent(
        """\
        HEADER    TINY PROTEIN FOR TESTS
        ATOM      1  N   GLY A   1      11.000  20.000  30.000  1.00 10.00           N
        ATOM      2  CA  GLY A   1      12.000  20.000  30.000  1.00 10.00           C
        ATOM      3  C   GLY A   1      12.500  21.300  30.500  1.00 10.00           C
        ATOM      4  O   GLY A   1      11.900  22.300  30.300  1.00 10.00           O
        ATOM      5  N   ALA A   2      13.700  21.300  31.100  1.00 10.00           N
        ATOM      6  CA  ALA A   2      14.300  22.500  31.700  1.00 10.00           C
        ATOM      7  C   ALA A   2      15.200  22.200  32.900  1.00 10.00           C
        ATOM      8  O   ALA A   2      15.000  21.200  33.600  1.00 10.00           O
        ATOM      9  CB  ALA A   2      15.100  23.300  30.700  1.00 10.00           C
        ATOM     10  N   GLY A   3      16.200  23.000  33.100  1.00 10.00           N
        ATOM     11  CA  GLY A   3      17.100  22.900  34.200  1.00 10.00           C
        ATOM     12  C   GLY A   3      18.000  24.100  34.300  1.00 10.00           C
        ATOM     13  O   GLY A   3      18.300  24.700  33.300  1.00 10.00           O
        ATOM     14  N   GLY B   1       1.000   2.000   3.000  1.00 10.00           N
        ATOM     15  CA  GLY B   1       2.000   2.000   3.000  1.00 10.00           C
        ATOM     16  C   GLY B   1       2.500   3.300   3.500  1.00 10.00           C
        ATOM     17  O   GLY B   1       1.900   4.300   3.300  1.00 10.00           O
        HETATM   18  O   HOH A 100      20.000  20.000  20.000  1.00 30.00           O
        HETATM   19  O   HOH A 101      21.000  20.000  20.000  1.00 30.00           O
        HETATM   20  ZN   ZN A 200      25.000  25.000  25.000  1.00 15.00          ZN
        HETATM   21  C1  LIG A 300      30.000  30.000  30.000  1.00 20.00           C
        HETATM   22  C2  LIG A 300      31.000  30.000  30.000  1.00 20.00           C
        HETATM   23  C3  LIG A 300      31.000  31.000  30.000  1.00 20.00           C
        HETATM   24  C4  LIG A 300      30.000  31.000  30.000  1.00 20.00           C
        END
        """
    ).encode("utf-8")
