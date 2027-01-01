"""
Notebook views of Herbie objects.

These are plain HTML and CSS. There is no JavaScript, which notebooks that are
not trusted would block, and there are no element ids, which would clash when an
object is shown twice. Colours come from the notebook, so light and dark themes
both work. Without the style sheet the pages are still readable.
"""

from __future__ import annotations

import functools
from collections.abc import Iterable, Sequence
from html import escape
from typing import TYPE_CHECKING

from herbie.v2._contents import format_size, plural
from herbie.v2._display import (
    LOOKED_UP,
    SYMBOLS,
    WORDS,
    CollectionView,
    FileView,
    ModelView,
    OptionView,
    State,
    collection_view,
    file_views,
    view,
)
from herbie.v2.logo import LOGO

if TYPE_CHECKING:
    from herbie.v2._base import HerbieModel
    from herbie.v2._collection import HerbieCollection
    from herbie.v2._contents import Contents

_LINE = "rgba(128,128,128,.35)"
# The list of links lies on top of the page, so it needs the colors of the page:
# those of Jupyter, VS Code, Colab or the documentation, or else of the browser.
_BACK = (
    "var(--jp-layout-color1, var(--vscode-editor-background, "
    "var(--colab-primary-surface-color, var(--pst-color-background, Canvas))))"
)
_TEXT = (
    "var(--jp-ui-font-color1, var(--vscode-editor-foreground, "
    "var(--colab-primary-text-color, var(--pst-color-text-base, CanvasText))))"
)
_CSS = f"""
.herbie {{max-width: 960px; padding: 10px 14px; border: 1px solid {_LINE};
  border-radius: 6px; line-height: 1.45; font-family: system-ui, sans-serif;
  font-size: 13px}}
.herbie p {{margin: 2px 0}}
.herbie .hb-head {{display: flex; align-items: flex-start; gap: 12px;
  margin-bottom: 6px}}
.herbie .hb-logo {{flex: none; line-height: 0; margin-top: 3px}}
.herbie .hb-logo svg {{height: 20px; width: auto; max-width: none}}
.herbie .hb-title {{flex: 1; margin: 0; font-size: 1.25em}}
.herbie .hb-type {{flex: none; padding: 1px 9px; border: 1px solid {_LINE};
  border-radius: 11px; background: rgba(128,128,128,.12); white-space: nowrap}}
.herbie .hb-info {{flex: none; position: relative; margin: 0}}
.herbie .hb-info summary {{list-style: none; width: 20px; height: 20px; padding: 0;
  border: 1px solid; border-radius: 50%; text-align: center; opacity: .72;
  font: italic bold 14px/20px Georgia, serif}}
.herbie .hb-info summary::-webkit-details-marker {{display: none}}
.herbie .hb-info summary:hover, .herbie .hb-info[open] summary {{opacity: 1}}
.herbie .hb-links {{position: absolute; right: 0; top: 28px; z-index: 10;
  width: max-content; max-width: 320px; padding: 8px 14px; border: 1px solid {_LINE};
  border-radius: 6px; box-shadow: 0 4px 16px rgba(0,0,0,.25);
  background: {_BACK}; color: {_TEXT}}}
.herbie .hb-soft {{opacity: .72}}
.herbie .hb-status {{margin: 8px 0; padding: 3px 10px; border-left: 4px solid #888}}
.herbie .hb-saved, .herbie .hb-found {{border-color: #2e9e4f}}
.herbie .hb-missing {{border-color: #d64545}}
.herbie .hb-unsure {{border-color: #c98a00}}
.herbie details {{margin: 6px 0; padding: 0; border: 0; background: none}}
.herbie summary {{cursor: pointer; padding: 2px 0}}
.herbie .hb-scroll {{max-height: 24em; overflow: auto; border: 1px solid {_LINE}}}
.herbie table {{border-collapse: collapse; margin: 0; font-size: 1em;
  table-layout: auto}}
.herbie .hb-scroll > table {{width: 100%}}
.herbie table th, .herbie table td {{text-align: left; vertical-align: top;
  padding: 3px 10px 3px 6px; border: 0; border-bottom: 1px solid {_LINE};
  white-space: normal; max-width: none}}
.herbie table .hb-num {{text-align: right; white-space: nowrap}}
.herbie table .hb-mark {{text-align: center; padding: 1px 5px}}
.herbie table .hb-key {{white-space: nowrap}}
.herbie .hb-scroll th code {{display: inline-block; max-width: 12em;
  white-space: normal; overflow-wrap: anywhere}}
.herbie code {{font-size: .95em; padding: 0; background: none; color: inherit}}
.herbie .hb-files {{display: flex; flex-wrap: wrap; align-items: center;
  gap: 4px 6px; margin: 4px 0}}
.herbie .hb-slides {{order: 1; flex: 0 0 100%; display: flex; overflow-x: auto;
  scroll-snap-type: x mandatory; scroll-behavior: smooth; box-sizing: border-box;
  border: 1px solid {_LINE}; border-radius: 4px}}
.herbie .hb-slide {{flex: 0 0 100%; min-width: 0; box-sizing: border-box;
  padding: 6px 12px; overflow-x: auto; scroll-snap-align: start;
  scroll-snap-stop: always}}
.herbie .hb-slide p code {{overflow-wrap: anywhere}}
.herbie .hb-slides::scroll-button(*) {{width: 34px; height: 26px; padding: 0;
  border: 1px solid {_LINE}; border-radius: 4px; background: none; color: inherit;
  font: 16px/1 system-ui, sans-serif; cursor: pointer}}
.herbie .hb-slides::scroll-button(left) {{content: "←" / "Previous file"}}
.herbie .hb-slides::scroll-button(right) {{content: "→" / "Next file"}}
.herbie .hb-slides::scroll-button(*):disabled {{opacity: .3; cursor: default}}
@supports selector(::scroll-button(left)) {{
  .herbie .hb-slides {{scrollbar-width: none}}
  .herbie .hb-sideways {{display: none}}}}
.herbie pre {{margin: 4px 0; padding: 8px 10px; border: 1px solid {_LINE};
  border-radius: 4px; background: none; color: inherit; overflow: auto}}
"""


def _tag(name: str, content: str, css: str = "") -> str:
    attribute = f' class="{css}"' if css else ""
    return f"<{name}{attribute}>{content}</{name}>"


def _page(*parts: str) -> str:
    return f'<div class="herbie"><style>{_CSS}</style>{"".join(parts)}</div>'


def _fold(title: str, content: str, *, is_open: bool = False) -> str:
    start = "<details open>" if is_open else "<details>"
    return f"{start}<summary>{title}</summary>{content}</details>"


def _link(text: str, url: str) -> str:
    """Return a link, or only the text if the address is not on the web."""
    if not url.startswith(("https://", "http://")):
        return escape(text)
    return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(text)}</a>'


def _table(headings: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    """Return a table. The cells must be HTML; the first names the row."""
    right = {i for i, h in enumerate(headings) if h in ("Size", "Fields")}
    css = {True: "hb-num", False: ""}
    head = "".join(
        f'<th scope="col" class="{css[i in right]}">{escape(h)}</th>'
        for i, h in enumerate(headings)
    )
    body = "".join(
        "<tr>"
        + "".join(
            f'<th scope="row" class="hb-key">{cell}</th>'
            if i == 0
            else _tag("td", cell, css[i in right])
            for i, cell in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


@functools.cache
def _logo() -> str:
    """Return the logo; its letters have the color of the text around it."""
    svg = LOGO.read_text(encoding="utf-8").replace("#181818", "currentColor")
    return svg.replace("<svg ", '<svg role="img" aria-label="Herbie" ', 1).strip()


def _header(
    name: str, about: str, kind: str, files: int, links: Sequence[tuple[str, str]]
) -> str:
    """
    Return the logo, the name, and what kind of object it is.

    Links about the model are behind an icon.
    """
    label = _tag("span", f"<b>{kind}</b> · {plural(files, 'file')}", "hb-type")
    title = f'<b>{escape(name)}</b> <span class="hb-soft">{escape(about)}</span>'
    info = ""
    if links:
        items = "".join(_tag("p", _link(label, url)) for label, url in links)
        info = (
            '<details class="hb-info"><summary title="Links about this model" '
            'aria-label="Links about this model">i</summary>'
            f'<div class="hb-links"><p><b>About this model</b></p>{items}</div>'
            "</details>"
        )
    return _tag(
        "div",
        f'<span class="hb-logo">{_logo()}</span>{_tag("p", title, "hb-title")}'
        f"{label}{info}",
        "hb-head",
    )


def _contents_table(contents: Contents) -> str:
    headings = contents.columns()
    rows = [
        [
            _tag("code", escape(row[heading]))
            if heading == "Variable"
            else escape(row[heading])
            for heading in headings
        ]
        for row in contents.rows()
    ]
    # The box scrolls, so people without a mouse must be able to reach it.
    return (
        '<div class="hb-scroll" tabindex="0" role="region" aria-label="Contents">'
        f"{_table(headings, rows)}</div>"
    )


def contents_html(contents: Contents) -> str:
    """Return the notebook view of ``H.contents()``."""
    title = _tag("p", f"<b>{escape(contents.title)}</b>")
    summary = _tag("p", escape(contents.summary), "hb-soft")
    if not contents.fields:
        return _page(title, summary)
    hint = ""
    if contents.example:
        hint = _tag(
            "p",
            "Search with, for example, "
            f"<code>.inventory({escape(repr(contents.example))})</code>",
            "hb-soft",
        )
    return _page(title, summary, _contents_table(contents), hint)


def _status(state: State, text: str) -> str:
    return _tag("p", f"<b>{escape(text)}</b>", f"hb-status hb-{state}")


def _code(lines: Sequence[tuple[str, str]]) -> str:
    width = max(len(code) for code, _ in lines)
    text = "\n".join(f"{code:<{width}}  # {why}" for code, why in lines)
    return _tag("p", "<b>Next steps</b>") + f"<pre><code>{escape(text)}</code></pre>"


_MANY_VALUES = 12


def _possible(option: OptionView) -> str:
    """Return what an option is for and the values it can have."""
    lines = [
        (f"<b>{escape(value)}</b>" if value == option.value else escape(value))
        + (f" – {escape(text)}" if text else "")
        for value, text in option.choices
    ]
    if not any(text for _, text in option.choices):
        lines = [", ".join(lines)] if lines else []
    if option.is_open:
        lines.append("or any other value" if lines else "any value")
    values = "<br>".join(lines)
    if len(lines) > _MANY_VALUES:
        values = _fold(f"{len(option.choices)} values", values)
    about = _tag("span", escape(option.help), "hb-soft") if option.help else ""
    return f"{about}{'<br>' if about else ''}{values}"


def _options(
    options: Sequence[OptionView],
    common: Sequence[OptionView],
    schedule: Sequence[tuple[str, str]] = (),
) -> str:
    """Return the values in use, with every other possibility folded away."""
    chosen = " · ".join(
        f"{escape(option.name)} = <b>{escape(option.value)}</b>"
        + (" (automatic)" if option.automatic else "")
        for option in options
        if option.value is not None
    )
    rows = [
        [escape(option.name), escape(option.shown), _possible(option)]
        for option in (*options, *common)
    ]
    table = _table(["Option", "Value", "Possible values"], rows)
    if schedule:
        times = [[escape(name), escape(text)] for name, text in schedule]
        table += _table(["Schedule", "Of this run and product"], times)
    title = f"<b>Options</b> {chosen}" if chosen else "<b>Options</b>"
    return _fold(title, table)


def _sources(item: ModelView | FileView) -> str:
    """Return the links to every source, and the files on this computer."""
    rows = []
    for source in item.sources:
        name = escape(source.name)
        indexes = [
            _link(ending, url)
            + (f" ({WORDS[state]})" if state in ("missing", "unsure") else "")
            for ending, url, state in source.indexes
        ]
        rows.append(
            [
                f"<b>{name}</b> (in use)" if source.active else name,
                escape(WORDS[source.state]),
                format_size(source.size),
                _link(source.kind, source.url) if source.url else LOOKED_UP,
                " ".join(indexes) or "none",
            ]
        )
    table = _table(["Source", "File", "Size", "Data", "Index"], rows)

    local = _tag("p", f"Folder: <code>{escape(str(item.folder))}</code>")
    if item.files:
        local += _table(
            ["File on this computer", "Has", "Size"],
            [
                [_tag("code", escape(name)), escape(kind), format_size(size)]
                for name, kind, size in item.files
            ],
        )
    return table + local


def _sources_fold(item: ModelView) -> str:
    names = ", ".join(escape(source.name) for source in item.sources)
    saved = f" · {plural(len(item.files), 'local file')}" if item.files else ""
    return _fold(f"<b>Sources and files</b> {names}{saved}", _sources(item))


def model_html(model: HerbieModel) -> str:
    """Return the notebook view of a model object."""
    item = view(model)
    if item.contents is None:
        contents = ""
        how = (
            "Run <code>H.contents()</code> to list the variables. "
            "It only reads the small index file."
            if item.has_index
            else "No index is published for this file. "
            "<code>H.contents()</code> lists the variables by reading the start of "
            "each field, which takes a little longer."
        )
        if item.state != "missing":
            contents = _tag("p", f"<b>Contents</b> {how}")
    else:
        contents = _fold(
            f"<b>Contents</b> {escape(item.contents.summary)}",
            _contents_table(item.contents),
            is_open=True,
        )
    return _page(
        _header(item.name, item.description, "HerbieModel", 1, item.links),
        _tag(
            "p",
            f"Run <b>{item.run:%Y-%m-%d %H:%M} UTC</b> · "
            f"lead time <b>{item.step} h</b> · "
            f"valid <b>{item.valid:%Y-%m-%d %H:%M} UTC</b>",
        ),
        _status(item.state, item.status),
        *(_tag("p", escape(note)) for note in item.notes),
        contents,
        _options(item.options, item.common, item.schedule),
        _sources_fold(item),
        _code(item.code),
    )


_MAX_CELLS = 3000


def _grid(item: CollectionView) -> str:
    """Return a table with a row for each run and a column for each step."""
    runs = item.runs[: max(1, _MAX_CELLS // len(item.steps))]
    head = "".join(
        f'<th scope="col" class="hb-mark">{step}</th>' for step in item.steps
    )
    rows = "".join(
        f'<tr><th scope="row" class="hb-key">{run:%Y-%m-%d %H:%M}</th>'
        + "".join(
            f'<td class="hb-mark" title="{WORDS[state]}">{SYMBOLS[state]}</td>'
            for step in item.steps
            for state in [item.states[run, step]]
        )
        + "</tr>"
        for run in runs
    )
    key = " · ".join(f"{SYMBOLS[state]} {WORDS[state]}" for state, _ in item.counts)
    if hidden := len(item.runs) - len(runs):
        key += f" · {plural(hidden, 'more run')} not shown"
    return (
        '<div class="hb-scroll" tabindex="0" role="region" aria-label="Files">'
        f'<table><thead><tr><th scope="col">Run (UTC) / lead time (h)</th>{head}'
        f"</tr></thead><tbody>{rows}</tbody></table></div>{_tag('p', key, 'hb-soft')}"
    )


_MAX_SLIDES = 50


def _browse(collection: HerbieCollection) -> str:
    """
    Return the sources of each file, with one file in view at a time.

    The files are next to each other in a box that scrolls sideways, and stops at
    each of them. New browsers add buttons with arrows; in others there is a scroll
    bar instead. The arrow keys work in all of them.
    """
    total = len(collection)
    slides = []
    for item in file_views(collection, _MAX_SLIDES):
        options = "".join(
            f" · {escape(name)} <b>{escape(value)}</b>" for name, value in item.options
        )
        slides.append(
            _tag(
                "div",
                _tag(
                    "p",
                    f"File <b>{item.position + 1} of {total:,}</b> · "
                    f"<code>H[{item.position}]</code>",
                )
                + _tag(
                    "p",
                    f"Run <b>{item.run:%Y-%m-%d %H:%M} UTC</b> · "
                    f"lead time <b>{item.step} h</b>{options}",
                )
                + _status(item.state, item.status)
                + _sources(item),
                "hb-slide",
            )
        )
    more = ""
    if total > len(slides):
        after = f"H[{len(slides)}:{min(total, 2 * len(slides))}]"
        more = _tag(
            "p",
            f"These are the first {len(slides)} files. "
            f"<code>{after}</code> shows the next ones.",
            "hb-soft",
        )
    how = _tag("span", "Scroll sideways for the other files", "hb-soft hb-sideways")
    box = (
        '<div class="hb-slides" tabindex="0" role="region" '
        f'aria-label="Sources of each file">{"".join(slides)}</div>'
    )
    return _fold(
        f"<b>Sources and files</b> of each of the {plural(total, 'file')}",
        _tag("div", (how if total > 1 else "") + box, "hb-files") + more,
    )


def collection_html(collection: HerbieCollection) -> str:
    """Return the notebook view of several files."""
    item = collection_view(collection)
    states = [state for state, _ in item.counts]
    # Some files missing is a warning; only all of them missing is a failure.
    state: State = states[0] if len(states) == 1 else "unsure"
    return _page(
        _header(
            item.name,
            item.description,
            "HerbieCollection",
            len(item.files),
            item.links,
        ),
        _tag(
            "p",
            f"Runs <b>{escape(item.run_text)}</b> · "
            f"lead times <b>{escape(item.step_text)}</b>",
        ),
        _status(state, item.status),
        _tag("p", escape(item.selection)) if item.selection else "",
        _fold("<b>Files</b>", _grid(item), is_open=True) if item.checked else "",
        _options(item.options, item.common),
        _browse(collection),
        _code(item.code),
    )
