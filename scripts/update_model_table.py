"""
Write the table of supported models of the documentation.

    uv run python scripts/update_model_table.py

The table is made from the model templates, so it cannot disagree with them.
Run this after adding or changing a model; a test fails if it was forgotten.
"""

from __future__ import annotations

import warnings
from pathlib import Path

from herbie.v2 import models

FILE = Path(__file__).parents[1] / "docs" / "v2" / "model_table.inc"

FAMILIES = {
    "Global": "GFS GDAS CFS GALWEM NAVGEM NAVGEM_GODAE",
    "Global ensembles": "GEFS GEFS_BC GEFSReforecast NAEFS CMCE FENS",
    "ECMWF": "IFS AIFS",
    "AI models": "AIGFS AIGEFS HGEFS GraphCastGFS FourCastNetGFS",
    "Regional": "HRRR HRRRAK RRFS RRFSFireWx REFS RAP RAPHistorical NAM HIRESW HREF",
    "Analyses, blends and guidance": (
        "RTMA RTMA_AK RTMA_RU URMA CORe NLDAS NBM NBMQMD LAMP NDFD DAFS SPCPost UVI"
    ),
    "Gridded observations": "MRMS StageIV CCPA NSST SeaIce CIP GTGN",
    "Canada": "GDPS RDPS HRDPS",
    "Hurricanes": "HAFSA HAFSB HWRF",
    "Air quality": "AQM Smoke Dust",
    "Waves": "GFSWave GDASWave GEFSWaveReforecast FENSWave GLWU NWPS",
    "Ocean and storm surge": "RTOFS STOFS2D STOFS3D ETSS PETSS",
}
SOURCES = {
    "aws": "AWS",
    "google": "Google",
    "azure": "Azure",
    "nomads": "NOMADS",
    "ncep": "NCEP",
    "ecmwf": "ECMWF",
    "msc": "MSC Datamart",
    "ncei": "NCEI",
    "ncar_rda": "NCAR",
    "ftpprd": "NCEP FTPPRD",
    "pando": "Utah",
    "navgem": "GODAE",
    "nogaps": "GODAE",
}
REQUIRED = {
    "HAFSA": {"storm": "13l"},
    "HAFSB": {"storm": "13l"},
    "HWRF": {"storm": "zita08p"},
    "NWPS": {"office": "box"},
}
NO_FILES_LEFT = ("HREF", "NAVGEM_GODAE")


def dates(model: type, sources: list[str]) -> str:
    """Say which runs can be downloaded."""
    if model.__name__ in NO_FILES_LEFT:
        return "Ended, no files left"
    first = f"{model.FIRST_RUN:%Y-%m}" if model.FIRST_RUN else ""
    if model.LAST_RUN:
        return f"{first} to {model.LAST_RUN:%Y-%m}"
    if first:
        return f"Since {first}"
    return "Last few days" if sources in (["NOMADS"], ["MSC Datamart"]) else "Archive"


def row(name: str) -> str:
    """Describe one model."""
    model = getattr(models, name)
    run = f"{model.LAST_RUN or '2026-12-22'}"[:10]
    H = model(run, verbose=False, **REQUIRED.get(name, {}))
    sources = [
        *dict.fromkeys(SOURCES.get(key.split("_grib")[0], "") for key in H.SOURCES)
    ]
    sources = [source for source in sources if source]
    products = len(model.PARAMS.get("product", {}).get("valid") or [])
    options = [f"{products} products"] if products > 1 else []
    options += [f"`{key}`" for key in model.PARAMS if key != "product"]
    about = model.MODEL_DESCRIPTION.replace(" -- ", ", ").replace(" — ", ", ")
    cells = (
        f"`{name}`",
        about,
        ", ".join(options),
        ", ".join(sources),
        dates(model, sources),
    )
    return "| " + " | ".join(cells) + " |"


def table() -> str:
    """Return the tables of all families as Markdown."""
    listed = [name for names in FAMILIES.values() for name in names.split()]
    if wrong := set(listed) ^ set(models.__all__):
        raise ValueError(f"Correct FAMILIES in {Path(__file__).name}: {sorted(wrong)}")
    lines = ["<!-- Made by scripts/update_model_table.py; do not edit. -->", ""]
    for family, names in FAMILIES.items():
        lines += [
            f"**{family}**",
            "",
            "| Class | Model | Options | Sources | Runs |",
            "|---|---|---|---|---|",
            *(row(name) for name in names.split()),
            "",
        ]
    return "\n".join(lines)


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    FILE.write_text(table(), encoding="utf-8", newline="\n")
    print(f"{len(models.__all__)} models written to {FILE}")
