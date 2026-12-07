"""Labelled, fictional evaluation cases for the side-by-side comparison
(docs/AI_OPPORTUNITIES_PLAN.md). Every name and item is invented.

Line cases: a supplier's wording, the PO (or requisition) lines it could belong to, and
the correct answer (index into ``candidates``), or ``None`` when no line is correct, so
that a wrong suggestion is counted as an error, not a near-miss.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LineCase:
    name: str
    wording: str
    candidates: tuple[str, ...]
    expected: int | None


@dataclass(frozen=True)
class VendorCase:
    name: str
    printed: str
    expected: str | None  # display name of the right vendor, or None


STEEL_PO = (
    "Steel beam W8x31, 20 ft",
    "Steel beam W8x31, 40 ft",
    "Steel beam W12x26, 30 ft",
    "Base plate 1/2 in, galvanized",
)
REBAR_PO = ("Rebar #4 grade 60, 20 ft", "Rebar #5 grade 60, 20 ft", "Tie wire 16 ga roll")
CONCRETE_PO = ("Concrete 4000 psi ready mix", "Concrete 3000 psi ready mix", "Pump truck hour")
LUMBER_PO = (
    "Lumber 2x4 stud 8 ft",
    "Lumber 2x6 stud 10 ft",
    "Plywood 3/4 in CDX sheet",
    "OSB 7/16 in sheet",
)
ELECTRICAL_PO = ("EMT conduit 3/4 in, 10 ft", "EMT conduit 1 in, 10 ft", "Copper wire 12 AWG THHN")
PLUMBING_PO = (
    "PVC pipe 2 in schedule 40, 10 ft",
    "PVC pipe 4 in schedule 40, 10 ft",
    "Copper pipe 3/4 in type L",
)
DRYWALL_PO = ("Drywall 5/8 in type X, 4x8 sheet", "Drywall 1/2 in regular, 4x8 sheet")

LINE_CASES: tuple[LineCase, ...] = (
    # Exact or trivially normalized wording: today's rules already match these.
    LineCase("exact", "Steel beam W8x31, 20 ft", STEEL_PO, 0),
    LineCase("exact-punctuation", "STEEL BEAM - W8x31 - 20 FT", STEEL_PO, 0),
    LineCase("exact-rebar", "Rebar #5 grade 60, 20 ft", REBAR_PO, 1),
    # Supplier abbreviations and order: the common false exception.
    LineCase("beam-feet-mark", "W8x31 beam 20'", STEEL_PO, 0),
    LineCase("beam-spaced", "W 8 X 31 BM 40-FT", STEEL_PO, 1),
    LineCase("beam-w12", "Wide flange W12 x 26 x 30'", STEEL_PO, 2),
    LineCase("plate", 'Galv base plate 1/2"', STEEL_PO, 3),
    LineCase("rebar-abbrev", "#4 reinf bar gr60 20ft", REBAR_PO, 0),
    LineCase("rebar-no", "No. 5 rebar Gr 60 - 20 ft lengths", REBAR_PO, 1),
    LineCase("tie-wire", "16 gauge tie wire, rolls", REBAR_PO, 2),
    LineCase("concrete-abbrev", "4000 PSI conc. ready-mix", CONCRETE_PO, 0),
    LineCase("concrete-3000", "Rdymix 3000psi", CONCRETE_PO, 1),
    LineCase("pump", "Concrete pump truck - per hour", CONCRETE_PO, 2),
    LineCase("stud", "2 x 4 x 8' stud", LUMBER_PO, 0),
    LineCase("stud-2x6", "2x6x10 studs", LUMBER_PO, 1),
    LineCase("plywood", '3/4" CDX ply', LUMBER_PO, 2),
    LineCase("osb", "7/16 OSB sheathing", LUMBER_PO, 3),
    LineCase("emt", '3/4" EMT 10 ft', ELECTRICAL_PO, 0),
    LineCase("emt-1in", "1 in. EMT conduit (10')", ELECTRICAL_PO, 1),
    LineCase("wire", "THHN 12 AWG Cu wire", ELECTRICAL_PO, 2),
    LineCase("pvc", "2\" Sch 40 PVC pipe 10'", PLUMBING_PO, 0),
    LineCase("pvc-4", "4 inch PVC SCH40 x 10ft", PLUMBING_PO, 1),
    LineCase("copper", 'Type L copper 3/4"', PLUMBING_PO, 2),
    LineCase("drywall-x", '5/8" Type X gyp board 4x8', DRYWALL_PO, 0),
    LineCase("drywall-reg", "1/2 in sheetrock 4 x 8", DRYWALL_PO, 1),
    # Catalogue names that share no words with our PO: only a model (or a learned alias)
    # could know; the mock is not expected to get these.
    LineCase("catalogue-name", "Item SB-831-20 structural member", STEEL_PO, 0),
    LineCase("catalogue-name-2", "Product 4471-B", REBAR_PO, None),
    # Items that are NOT on the PO: any suggestion is wrong.
    LineCase("not-on-po-size", "Steel beam W10x45, 20 ft", STEEL_PO, None),
    LineCase("not-on-po-item", "Safety fence panel 6 ft", STEEL_PO, None),
    LineCase("not-on-po-grade", "Rebar #6 grade 60, 20 ft", REBAR_PO, None),
    LineCase("not-on-po-strength", "Concrete 5000 psi ready mix", CONCRETE_PO, None),
    LineCase("freight", "Freight / delivery charge", LUMBER_PO, None),
)

VENDORS = (
    "ABC Steel Supply",
    "Metro Concrete & Materials",
    "BuildPro Electrical",
    "Northstar Lumber",
    "Citywide Plumbing Supply",
    "Northside Lumber Yard",
)

VENDOR_CASES: tuple[VendorCase, ...] = (
    VendorCase("exact", "ABC Steel Supply", "ABC Steel Supply"),
    VendorCase("suffix", "ABC Steel Supply Co., Inc.", "ABC Steel Supply"),
    VendorCase("ampersand", "Metro Concrete and Materials LLC", "Metro Concrete & Materials"),
    VendorCase("short", "ABC Steel", "ABC Steel Supply"),
    VendorCase("typo", "Nortstar Lumber", "Northstar Lumber"),
    VendorCase("case", "BUILDPRO ELECTRICAL", "BuildPro Electrical"),
    VendorCase("dba", "Citywide Plumbing Supply Corporation", "Citywide Plumbing Supply"),
    VendorCase("unknown", "Riverbend Glass & Glazing", None),
    VendorCase("unknown-2", "Summit Roofing Co.", None),
)


# Held-out cases, written after the rules were tuned on LINE_CASES and never used to tune
# them. Results on this set are the fairer estimate; report both.
MASONRY_PO = ("CMU block 8 in standard", "CMU block 12 in standard", "Mortar type S 80 lb bag")
SITE_PO = (
    "Silt fence 36 in x 100 ft roll",
    "Geotextile fabric 12.5 ft x 360 ft",
    "Gravel #57 stone ton",
)
FINISH_PO = (
    "Paint interior eggshell white 5 gal",
    "Primer PVA 5 gal",
    "Caulk siliconized white tube",
)
HOLDOUT_LINE_CASES: tuple[LineCase, ...] = (
    LineCase("h-cmu", '8" CMU std block', MASONRY_PO, 0),
    LineCase("h-cmu-12", "12 inch concrete masonry unit, standard", MASONRY_PO, 1),
    LineCase("h-mortar", "Type S mortar mix 80# bags", MASONRY_PO, 2),
    LineCase("h-silt", "Silt fence 36\" x 100'", SITE_PO, 0),
    LineCase("h-geo", "Woven geotextile 12.5' x 360'", SITE_PO, 1),
    LineCase("h-gravel", "No. 57 stone (per ton)", SITE_PO, 2),
    LineCase("h-paint", "Eggshell int. paint, white, 5-gal pail", FINISH_PO, 0),
    LineCase("h-primer", "PVA drywall primer 5 gallon", FINISH_PO, 1),
    LineCase("h-caulk", "White siliconized acrylic caulk 10.1 oz", FINISH_PO, 2),
    LineCase("h-cmu-6", "6 in CMU block", MASONRY_PO, None),
    LineCase("h-paint-gloss", "Exterior gloss paint 1 gal", FINISH_PO, None),
    LineCase("h-sand", "Mason sand per ton", SITE_PO, None),
)
