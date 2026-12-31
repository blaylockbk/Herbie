"""
Write the lists of supported models in the documentation.

These are the table of models, and the list with all options in ``docs/llms.txt``.

    uv run python scripts/update_model_table.py

They are made from the model templates, so they cannot disagree with them.
Run this after adding or changing a model; a test fails if it was forgotten.
"""

from __future__ import annotations

import warnings
from pathlib import Path

from herbie.v2 import models
from herbie.v2._typing import Option

FILE = Path(__file__).parents[1] / "docs" / "v2" / "model_table.inc"
LLMS_FILE = Path(__file__).parents[1] / "docs" / "llms.txt"
LLMS_START = "<!-- models: made by scripts/update_model_table.py; do not edit. -->\n"
LLMS_END = "<!-- end of models -->\n"

FAMILIES = {
    "Global": "GFS GDAS CFS GALWEM NAVGEM NAVGEM_GODAE",
    "Global ensembles": "GEFS GEFS_BC GEFSReforecast NAEFS CMCE FENS",
    "ECMWF": "IFS AIFS ERA5",
    "Met Office": "UKMOGlobal UKV",
    "Germany and France": "ICON AICON ARPEGE AROME AROME_OM MFWAM",
    "AI models": "AIGFS AIGEFS HGEFS HRRRCast GraphCastGFS FourCastNetGFS",
    "Regional": "HRRR HRRRAK RRFS RRFSFireWx REFS RAP RAPHistorical NAM HIRESW HREF",
    "Analyses, blends and guidance": (
        "RTMA RTMA_AK RTMA_RU URMA CDAS CORe NLDAS NBM NBMQMD LAMP NDFD DAFS SPCPost UVI"
    ),
    "Gridded observations": "MRMS StageIV CCPA NSST SeaIce CIP GTGN",
    "Canada": "GDPS RDPS HRDPS",
    "Hurricanes": "HAFSA HAFSB HWRF HMON",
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
    "ncar_gdex": "NCAR",
    "ftpprd": "NCEP FTPPRD",
    "pando": "Utah",
    "godae": "GODAE",
    "dwd": "DWD",
    "meteofrance": "Météo-France",
}
DAYS_ONLY = ("NOMADS", "MSC Datamart", "Météo-France")
"""Servers that delete files after some days."""
REQUIRED = {
    "HAFSA": {"storm": "13l"},
    "HAFSB": {"storm": "13l"},
    "HWRF": {"storm": "zita08p"},
    "HMON": {"storm": "zita08p"},
    "NWPS": {"office": "box"},
}
NO_FILES_LEFT = ("HREF",)
DELETED_SOON = ("HRRRCast",)
"""Models that a cloud archive only keeps for some days."""


def dates(model: type, sources: list[str]) -> str:
    """Say which runs can be downloaded."""
    if model.__name__ in NO_FILES_LEFT:
        return f"Ended {model.LAST_RUN:%Y-%m}, no files left"
    if model.KEEPS:
        return f"Last {round(model.KEEPS.days / 365)} years"
    first = f"{model.FIRST_RUN:%Y-%m}" if model.FIRST_RUN else ""
    if model.LAST_RUN:
        return f"{first} to {model.LAST_RUN:%Y-%m}"
    if first:
        return f"Since {first}"
    if sources == ["DWD"]:
        return "Last 24 hours"
    only_days = len(sources) == 1 and sources[0] in DAYS_ONLY
    if only_days or model.__name__ in DELETED_SOON:
        return "Last few days"
    return "Archive"


def sources_and_dates(name: str) -> tuple[list[str], str]:
    """Return the servers of a model, and which runs they have."""
    model = getattr(models, name)
    run = f"{model.LAST_RUN or '2026-12-22'}"[:10]
    H = model(run, verbose=False, **REQUIRED.get(name, {}))
    sources = [
        *dict.fromkeys(SOURCES.get(key.split("_grib")[0], "") for key in H.SOURCES)
    ]
    sources = [source for source in sources if source]
    return sources, dates(model, sources)


def description(model: type) -> str:
    """Return the description without dashes."""
    return model.MODEL_DESCRIPTION.replace(" -- ", ", ").replace(" — ", ", ")


def row(name: str) -> str:
    """Describe one model."""
    model = getattr(models, name)
    sources, runs = sources_and_dates(name)
    products = len(model.PARAMS.get("product", {}).get("valid") or [])
    options = [f"{products} products"] if products > 1 else []
    options += [f"`{key}`" for key in model.PARAMS if key != "product"]
    cells = (
        f"`{name}`",
        description(model),
        ", ".join(options),
        ", ".join(sources),
        runs,
    )
    return "| " + " | ".join(cells) + " |"


def option(name: str, about: Option) -> str:
    """Write one option as Python code, with its values and default."""

    def code(value: object) -> str:
        text = f"`{value!r}`".replace("'", '"')
        return f"**{text}**" if value == default else text

    default = about.get("default")
    valid = list(about.get("valid") or [])
    numbers = [value for value in valid if type(value) is int]
    if len(numbers) > 6 and numbers == list(range(numbers[0], numbers[-1] + 1)):
        # A long row of members: 0 to 30.
        others = [value for value in valid if value not in numbers]
        shown = [f"{code(numbers[0])} to {code(numbers[-1])}", *map(code, others)]
        if default in numbers[1:-1]:
            shown.append(code(default))
    elif len(valid) > 24:
        first = [default] if default in valid else []
        shown = [code(v) for v in [*first, *(v for v in valid if v != default)][:8]]
        shown.append(f"... ({len(valid)} values)")
    else:
        shown = [code(value) for value in valid]
    if not valid and default is not None:
        shown = [f"{code(default)}, ..."]
    text = f"`{name}`"
    if shown:
        text += f": {', '.join(shown)}"
    if note := about.get("help"):
        text += f" ({note})"
    return text


def llms_list() -> str:
    """Return the models with all options, for ``docs/llms.txt``."""
    lines = []
    for family, names in FAMILIES.items():
        lines += ["", f"#### {family}", ""]
        for name in names.split():
            model = getattr(models, name)
            _, runs = sources_and_dates(name)
            lines.append(f"- `{name}`: {description(model)}. Runs: {runs.lower()}.")
            lines += [f"  - {option(key, model.PARAMS[key])}" for key in model.PARAMS]
    return "\n".join([*lines, "", ""])


def llms_text() -> str:
    """Return ``docs/llms.txt`` with the current list of models."""
    before, _, rest = LLMS_FILE.read_text(encoding="utf-8").partition(LLMS_START)
    _, _, after = rest.partition(LLMS_END)
    if not after:
        raise ValueError(f"The comments around the models are gone from {LLMS_FILE}")
    return f"{before}{LLMS_START}{llms_list()}{LLMS_END}{after}"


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
    LLMS_FILE.write_text(llms_text(), encoding="utf-8", newline="\n")
    print(f"{len(models.__all__)} models written to {FILE} and {LLMS_FILE}")
