"""The browser validates every response with zod, so its enums must mirror ours.

A value the API can send and ``apps/web/lib/demo-schemas.ts`` does not list is
not a cosmetic mismatch: zod rejects the whole response and the tab shows an
error instead of the data. That is how a filled ADMET cache first reached the
page - the server answered 200 with 23 endpoints and the screen said
"something went wrong", because no value of ``Interpretation`` was in the
browser's list.

The two files have no import between them. This test is that import.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.schemas.demo import AdmetCategory, AdmetVerdict, Interpretation, OodStatus, PeakVerdict

SCHEMAS_TS = Path(__file__).resolve().parents[3] / "apps" / "web" / "lib" / "demo-schemas.ts"


def _zod_enum(source: str, name: str) -> set[str]:
    """The string literals of ``export const <name> = z.enum([...])``."""
    match = re.search(
        rf"export const {name}\s*=\s*z\.enum\(\s*\[(.*?)\]\s*\)", source, re.S
    )
    assert match, f"{name} not found in {SCHEMAS_TS.name}"
    return set(re.findall(r'"([^"]+)"', match.group(1)))


@pytest.mark.parametrize(
    ("enum_cls", "ts_name"),
    [
        (Interpretation, "interpretationSchema"),
        (AdmetCategory, "admetCategorySchema"),
        (AdmetVerdict, "admetVerdictSchema"),
        (OodStatus, "oodStatusSchema"),
        (PeakVerdict, "peakVerdictSchema"),
    ],
)
def test_the_browser_accepts_every_value_we_can_send(enum_cls, ts_name: str) -> None:
    if not SCHEMAS_TS.is_file():
        pytest.skip("web sources are not in this image")
    accepted = _zod_enum(SCHEMAS_TS.read_text(encoding="utf-8"), ts_name)
    ours = {member.value for member in enum_cls}
    assert not ours - accepted, (
        f"{enum_cls.__name__} can send {sorted(ours - accepted)}, which {ts_name} "
        f"rejects - the browser would discard the whole response."
    )
