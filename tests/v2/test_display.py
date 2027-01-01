"""Tests for ``H.contents()`` and for how objects look in notebooks."""

from __future__ import annotations

import io
import re
import warnings
from html import escape
from html.parser import HTMLParser

import polars as pl
import pytest

from herbie.v2 import AIFS, GFS, HRRR, IFS, models
from herbie.v2._console import console
from herbie.v2._contents import (
    Contents,
    _level,
    example_search,
    name_of,
    shorten_levels,
)
from herbie.v2._display import file_state, view
from herbie.v2._errors import DataNotFoundError
from herbie.v2._inventory import filter_inventory, read_index
from herbie.v2._typing import Common
from herbie.v2._variables import _table

from .conftest import FIXTURES, STORM

INDEXES = sorted(path.name for path in FIXTURES.glob("*.id*x")) + sorted(
    path.name for path in FIXTURES.glob("*.index")
)


class Page(HTMLParser):
    """Collects the tags, attributes and text of a page, and checks nesting."""

    VOID = ("br", "hr", "img", "input", "meta", "link")

    def __init__(self, html: str) -> None:
        super().__init__()
        self.open: list[str] = []
        self.tags: list[str] = []
        self.attributes: list[tuple[str, str | None]] = []
        self.text = ""
        self.feed(html)
        self.close()
        assert not self.open, f"never closed: {self.open}"

    def handle_starttag(self, tag, attrs):
        """Remember the tag."""
        self.tags.append(tag)
        self.attributes += attrs
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_endtag(self, tag):
        """Check that it closes the last one that was opened."""
        assert self.open.pop() == tag

    def handle_data(self, data):
        """Collect the text that people see."""
        if "style" not in self.open:
            self.text += data


def check_page(html: str) -> Page:
    """Check what must be true of every view, and return the parsed page."""
    page = Page(html)
    names = {name for name, _ in page.attributes}
    # Scripts are blocked in notebooks that are not trusted, and ids clash
    # when the same object is shown in two cells.
    assert "script" not in page.tags
    assert not {name for name in names if name.startswith("on")}
    assert "id" not in names
    assert not any(
        (value or "").startswith("javascript") for _, value in page.attributes
    )
    # A fixed text or background colour would clash with a light or dark theme.
    assert "background:#" not in html.replace(" ", "")
    assert ";color:#" not in html.replace(" ", "")
    return page


def inventory(name: str) -> pl.DataFrame:
    """Read one of the saved index files."""
    return read_index(FIXTURES / name, "file.grib2")


# ── Contents ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", INDEXES)
def test_contents_account_for_every_field(name):
    """The summary has the same fields and bytes as the inventory."""
    df = inventory(name)
    contents = Contents(df, name)
    table = contents.to_polars()
    column = "param" if "param" in df.columns else "variable"
    assert table["fields"].sum() == df.height == contents.fields
    assert set(table["variable"]) == set(df[column])
    assert len(contents) == df[column].n_unique()

    messages = df.unique("start_byte")
    size = (messages["end_byte"] - messages["start_byte"] + 1).sum()
    assert contents.size == size
    check_page(contents._repr_html_())
    assert str(contents.fields) in repr(contents)


def test_a_notebook_shows_the_contents_once(monkeypatch):
    """Rich shows things directly in a notebook, also when only text is wanted."""
    monkeypatch.setattr("rich.console._is_jupyter", lambda: True)
    monkeypatch.setattr("rich.jupyter.display", lambda *_: pytest.fail("shown twice"))
    assert "Variable" in repr(Contents(inventory(INDEXES[0]), "HRRR"))


@pytest.mark.parametrize("name", INDEXES)
def test_the_suggested_search_finds_something(name):
    """The code shown in a notebook works when it is copied."""
    df = inventory(name)
    found, translations = filter_inventory(df, example_search(df))
    assert not found.is_empty()
    assert not translations


@pytest.mark.parametrize("name", INDEXES)
def test_nearly_every_variable_has_a_readable_name(name):
    """Abbreviations are explained; wgrib2 does not know a few itself."""
    table = Contents(inventory(name), name).to_polars()
    unnamed = table.filter(pl.col("name") == "")["variable"].to_list()
    assert [v for v in unnamed if not v.startswith("var discipline")] == []


def test_the_last_message_gets_a_size_if_the_file_size_is_known(fake, ncep_file):
    """An index only tells where messages start."""
    model = fake.ncep()
    assert model.contents().size < len(ncep_file)
    model.resolve("main")
    assert model.contents().size == len(ncep_file)


def test_fields_in_one_message_are_counted_once():
    """RAP packs U and V wind together, and they are downloaded together."""
    df = inventory("rap_awp130pgrb_f06.idx")
    wind = Contents(df.filter(pl.col("variable").is_in(["UGRD", "VGRD"])), "wind")
    u, v = wind.to_polars()["bytes"]
    assert wind.size < u + v


def test_units_of_aifs_differ_from_ifs():
    """AIFS gives rain in kg m-2 and clouds in %, IFS in m and as a fraction."""
    assert name_of("tp", ["ecmwf"])[1] == "m"
    aifs = inventory("aifs_oper_f006.index").with_columns(model=pl.lit("aifs-single"))
    units = dict(Contents(aifs, "x").to_polars().select("variable", "units").rows())
    assert units["tp"] == "kg m-2"
    assert units["tcc"] == "%"
    assert units["2t"] == "K"


def test_the_table_of_names_is_sound():
    """Every line has its four parts, and no variable is listed twice."""
    path = FIXTURES.parents[2] / "src/herbie/v2/_variables.tsv"
    lines = path.read_text(encoding="utf-8").splitlines()[1:]
    assert all(line.count("\t") == 3 for line in lines)
    assert len(_table()) == len(lines) > 1500
    assert name_of("TMP_ISBL", ["msc", "ncep"]) == ("Temperature", "K")
    assert name_of("NOPE", ["ncep"]) == ("", "")


@pytest.mark.parametrize(
    ("variable", "name", "units"),
    [
        ("AirTemp", "Air temperature", "K"),
        ("AirTemp-Max", "Air temperature, maximum", "K"),
        ("Precip-Accum6h", "Precipitation, over 6 h", "kg m-2"),
        ("APCP-Accum12h", "Total precipitation, over 12 h", "kg m-2"),
        ("UVIndex-ClearSky", "UV index under a clear sky", ""),
        ("SomethingNew-Accum", "Something new, accumulated", ""),
        ("NOPE", "", ""),
    ],
)
def test_names_of_canadian_variables(variable, name, units):
    """Periods are explained, and names that are not in the table are split."""
    assert name_of(variable, ["msc", "ncep"]) == (name, units)


def test_variables_that_wgrib2_only_knows_by_number():
    """NCEP's table has names for some of them."""
    number = "var discipline=0 master_table=2 parmcat=7 parm=206"
    assert name_of(number, ["ncep", "wgrib2"]) == ("Critical angle", "°")


def test_canadian_levels_are_readable():
    """The codes in the file names are spelled out."""
    codes = {
        "ISBL_0500": "500 mb",
        "IsbL-0010": "10 mb",
        "IsbL-1000to0500": "1000–500 mb layer",
        "AGL-2m": "2 m above ground",
        "DBS-0to10cm": "0–10 cm below ground",
        "DBS-0-1cm": "0–1 cm below ground",
        "PVU-1.5": "1.5 PVU surface",
        "EAtm": "entire atmosphere",
        "NTAtm": "top of atmosphere",
        "Sfc": "surface",
    }
    df = pl.DataFrame({"filename": "x", "variable": "TMP", "level": list(codes)})
    assert df.select(_level(df)).to_series().to_list() == list(codes.values())


@pytest.mark.parametrize(
    ("levels", "short"),
    [
        (["2 m above ground", "80 m above ground", "surface"], "2, 80 m above ground; surface"),
        ([f"{p} mb" for p in range(100, 1001, 50)], "100–1000 mb (19 levels)"),
        (["entire atmosphere (considered as a single layer)"], "entire atmosphere"),
        (["0-0.1 m below ground"], "0-0.1 m below ground"),
        (["soil layer 1", "soil layer 2"], "soil layer 1, 2"),
        ([f"level {c}" for c in "abcdef"], "level a; level b; level c; level d; and 2 more"),
        ([], ""),
    ],
)  # fmt: skip
def test_levels_are_shortened(levels, short):
    """Long lists of levels become a range."""
    assert shorten_levels(levels) == short


def test_unusual_times_and_members_are_shown():
    """Accumulations matter; that everything is "6 hour fcst" does not."""
    rows = {
        r["Variable"]: r for r in Contents(inventory("hrrr_sfc_f06.idx"), "").rows()
    }
    assert "acc" in rows["APCP"]["Time"]
    assert rows["DPT"]["Time"] == ""
    members = Contents(inventory("ifs_enfo_0p25_f006_head.index"), "")
    assert "Details" in members.columns()
    assert any("member" in row["Details"] for row in members.rows())


def test_contents_can_be_searched(fake, ncep_file):
    """Search strings and Polars expressions work as in ``inventory()``."""
    model = fake.ncep()
    assert model.contents(":TMP:").fields == 2
    assert model.contents(pl.col("variable") == "RH").fields == 1
    nothing = model.contents(":NOPE:")
    assert (nothing.fields, len(nothing), nothing.size) == (0, 0, None)
    assert "no matching fields" in repr(nothing)
    check_page(nothing._repr_html_())


# ── One file ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", models.__all__)
def test_every_model_can_be_shown(name, capsys):
    """The view of each template is sound, before anything is known."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = getattr(models, name)("2024-06-15", **STORM.get(name, {}))
    page = check_page(model._repr_html_())
    assert model.MODEL_NAME in page.text
    assert "Not checked yet" in page.text
    for source in model.SOURCES.values():
        assert (("href", source.url) in page.attributes) is model._is_located

    # Every option can be seen, with all that it can be set to.
    options = {o.name: o for o in (*view(model).options, *view(model).common)}
    assert set(options) == {*model.PARAMS, *Common.__annotations__}
    for option, facts in model.PARAMS.items():
        shown = {value for value, _ in options[option].choices}
        for text in [value for value in shown if re.fullmatch(r"\d+–\d+", value)]:
            first, last = map(int, text.split("–"))
            shown |= {str(number) for number in range(first, last + 1)}
        values = facts.get("valid", facts.get("descriptions", []))
        assert {str(value) for value in values} <= shown
        for text in (facts.get("help", ""), *facts.get("descriptions", {}).values()):
            assert text in page.text
    model.status()
    printed = capsys.readouterr().out
    assert all(option in printed for option in options)


def test_the_status_follows_what_is_known(fake, server, ncep_file, ecmwf_file):
    """Not checked, found, downloaded and missing are told apart."""
    model = fake.ncep()
    assert view(model).status == "Not checked yet"
    model.contents()
    assert view(model).status == "Available from main"
    model.resolve("all")
    assert view(model).status.startswith("Available from main, ")
    assert view(model).contents is not None, "resolving keeps the contents"
    model.download()
    assert view(model).status.startswith("Downloaded, ")
    assert view(model).contents.size == len(ncep_file), "and so does downloading"

    index = server.files["/main/fake.2026122212.f06.grib2.idx"]
    model.local_path.with_name(model.local_path.name + ".idx").write_bytes(index)
    assert view(fake.ncep()).contents is not None, "read from the local index"

    missing = fake.ncep(step=9).resolve("all")
    assert view(missing).status == "Not found"
    assert "latest()" in view(missing).code[-1][0]

    server.faults["/main/fake.2026122212.f03.grib2"] = ["500"] * 20
    unsure = fake.ncep(step=3).resolve("all")
    assert view(unsure).status == "Could not check every source"
    assert file_state(fake.ecmwf().resolve())[0] == "found"


def test_a_missing_index_is_enough_to_say_not_found(fake):
    """``inventory()`` only asks for index files."""
    model = fake.ncep()
    with pytest.raises(DataNotFoundError):
        model.inventory()
    assert view(model).state == "missing"


def test_reasons_are_given_before_anything_is_checked():
    """A lead time that HRRR never has is pointed out right away."""
    page = check_page(HRRR("2026-12-23 01:00", step=40)._repr_html_())
    assert "normally has steps 0–18, not 40" in page.text
    assert "normally" not in HRRR("2026-12-23", step=40)._repr_html_()


def test_choices_that_the_model_made_are_shown():
    """The resolution of IFS depends on the date."""
    chosen = {option.name: option for option in view(IFS("2026-12-23")).options}
    assert (chosen["resolution"].value, chosen["resolution"].automatic) == ("0p1", True)
    asked = {o.name: o for o in view(IFS("2026-12-23", resolution="0p25")).options}
    assert not asked["resolution"].automatic
    assert "resolution" not in view(IFS("2026-12-23")).code[0][0]


@pytest.mark.parametrize(
    "model",
    [
        HRRR("2026-12-23 06:00", step=6, product="prs"),
        GFS("2026-12-23", step=12, product="pgrb2.0p50"),
        IFS("2026-12-23", step=24, resolution="0p25", product="enfo"),
        AIFS("2026-12-23"),
    ],
    ids=lambda model: model.MODEL_NAME,
)
def test_the_code_shown_makes_the_same_object(model):
    """Copying the first line of "Next steps" gives this object again."""
    code = view(model).code[0][0].removeprefix("H = ")
    again = eval(code, {type(model).__name__: type(model)})
    assert again.SOURCES == model.SOURCES
    assert (again.date, again.step) == (model.date, model.step)


def test_text_from_the_user_is_escaped(fake, tmp_path):
    """Names of folders cannot add HTML."""
    bad = "<b onclick=x>&"
    model = fake.ncep(save_dir=f"{tmp_path}/{bad}")
    assert bad in check_page(model._repr_html_()).text.replace("\\", "/")


def test_the_header_has_the_logo_and_the_links():
    """One file and many files begin alike. The links are folded away."""
    for shown in (GFS("2026-12-22"), GFS("2026-12-22", step=[0, 6])):
        html = shown._repr_html_()
        page = check_page(html)
        head = html[html.index('class="hb-head"') :]
        assert ("aria-label", "Herbie") in page.attributes
        assert 'fill="currentColor"' in head  # Readable in a dark theme too.
        info = head[head.index('<details class="hb-info">') :].split("</details>")[0]
        for label, url in GFS.MODEL_WEBSITES.items():
            assert f'href="{escape(url)}"' in info
            assert label in page.text


# ── Many files ─────────────────────────────────────────────────────────────


@pytest.fixture
def fast(fake, server, ncep_file):
    """Three lead times, of which one is not published."""
    fake.add_ncep("/main/fake.2026122212.f07.grib2")
    return fake.ncep_class()("2026-12-22 12:00", step=[6, 7, 8], **fake._defaults({}))


def test_a_collection_shows_which_files_exist(fast, server, capsys):
    """The table and the counts follow from what ``inventory()`` found."""
    page = check_page(fast._repr_html_())
    assert "3 files: 3 not checked" in page.text
    assert not server.requests

    with pytest.warns(UserWarning, match="1 of 3 files"):
        fast.inventory(":TMP:", verbose=False)
    server.requests.clear()
    page = check_page(fast._repr_html_())
    assert "3 files: 2 found, 1 not found" in page.text
    assert "4 fields in 2 files" in page.text
    assert page.text.count("✓") == 3  # Two files and the key
    fast.status()
    assert "2 found, 1 not found" in capsys.readouterr().out
    assert not server.requests


def test_contents_of_a_collection(fast):
    """Fields of all files are taken together."""
    with pytest.warns(UserWarning, match="1 of 3 files"):
        contents = fast.contents(verbose=False)
    assert contents.fields == 10
    assert contents.to_polars().filter(pl.col("variable") == "TMP")["fields"][0] == 4


def test_each_file_of_a_collection_can_be_looked_at(fast, server):
    """The sources, links and local files are there for every file."""
    with pytest.warns(UserWarning, match="1 of 3 files"):
        fast.inventory(":TMP:", verbose=False)
    fast[:1].download(":TMP:")
    server.requests.clear()
    html = fast._repr_html_()
    page = check_page(html)
    assert not server.requests
    slides = html.split('class="hb-slide"')[1:]
    assert len(slides) == 3
    for i, (slide, one) in enumerate(zip(slides, fast, strict=True)):
        assert f"<b>{i + 1} of 3</b> · <code>H[{i}]</code>" in slide
        assert f"lead time <b>{one.step} h</b>" in slide
        for source in one.SOURCES.values():
            assert f'href="{source.url}"' in slide
    assert "Available from main" in slides[0]
    assert "__subset-" in slides[0]
    assert "Not found" in slides[2]
    assert ("tabindex", "0") in page.attributes  # The arrow keys work.


def test_the_options_that_differ_are_shown_for_each_file():
    """Otherwise the files of two products look the same."""
    html = HRRR("2026-12-23", product=["sfc", "prs"])._repr_html_()
    first, second = html.split('class="hb-slide"')[1:]
    assert "product <b>sfc</b>" in first
    assert "product <b>prs</b>" in second


def test_the_kind_of_object_is_shown(capsys):
    """One file and several have different methods and results."""
    for H, kind in (
        (HRRR("2026-12-23"), "HerbieModel · 1 file"),
        (HRRR(["2026-12-23"]), "HerbieCollection · 1 file"),
        (HRRR("2026-12-23", step=[0, 1]), "HerbieCollection · 2 files"),
    ):
        assert kind in check_page(H._repr_html_()).text
        H.status()
        assert kind in capsys.readouterr().out


def test_a_large_collection_stays_small():
    """A year of hourly runs does not fill the notebook."""
    days = pl.datetime_range(
        pl.datetime(2024, 1, 1), pl.datetime(2024, 12, 31, 23), "1h", eager=True
    )
    fast = HRRR(days)
    model = fast.objects[0]
    from herbie.v2._http import Check

    model._checks[next(iter(model.SOURCES.values())).url] = Check("found")
    html = fast._repr_html_()
    assert "more runs not shown" in check_page(html).text
    assert len(html) < 700_000
    assert "<code>H[50:100]</code> shows the next ones" in html


@pytest.mark.parametrize("encoding", ["cp1252", "ascii", "utf-8"])
def test_console_prints_to_any_stream(monkeypatch, encoding):
    """A ✓ that the stream cannot hold does not stop a script."""
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding=encoding)
    monkeypatch.setattr("sys.stdout", stream)
    console.print("[bold green]✓ Done[/bold green] 2 files → here")
    stream.flush()
    mark, arrow = "✓→" if encoding == "utf-8" else "??"
    assert (
        raw.getvalue().decode(encoding).strip() == f"{mark} Done 2 files {arrow} here"
    )
