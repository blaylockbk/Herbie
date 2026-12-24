"""How Herbie objects are shown in terminals and notebooks.

Nothing in this module uses the network: it shows what is already known.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from herbie.v2._sources import DirectorySource, GribSource, ZarrSource

if TYPE_CHECKING:
    from herbie.v2._base import HerbieModel

console = Console()


def _fmt_size(n: float | None) -> str:
    if n is None:
        return "[dim]-[/dim]"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _index_label(source: GribSource, url: str) -> str:
    """Return the part of an index URL that differs from the GRIB URL."""
    return (
        url.removeprefix(source.url)
        if url.startswith(source.url)
        else ("." + url.rpartition(".")[2])
    )


def print_status(model: HerbieModel) -> None:
    """Print source availability and local files, without using the network."""
    from rich.console import Group

    # ── What do we know about each source? ────────────────────────────
    found_name = model.grib_source

    # Categorise sources
    grib_srcs = {n: s for n, s in model.SOURCES.items() if isinstance(s, GribSource)}
    dir_srcs = {
        n: s for n, s in model.SOURCES.items() if isinstance(s, DirectorySource)
    }
    zarr_srcs = {n: s for n, s in model.SOURCES.items() if isinstance(s, ZarrSource)}

    # Per-source known state read directly from _source_status
    source_known: dict[str, bool | None] = {
        n: model._known(s.url).exists for n, s in model.SOURCES.items()
    }

    def _indicator(known):
        if known is True:
            return "[green]✓[/green]"
        if known is False:
            return "[red]✗[/red]"
        return "[dim]·[/dim]"

    # ── Logo / header ──────────────────────────────────────────────────
    logo = Text()
    logo.append("▌", style="bold red on white")
    logo.append("▌", style="bold blue on #f0ead2")
    logo.append("Herbie", style="bold black on #f0ead2")
    logo.append(f" {model.MODEL_NAME}", style="bold cyan")
    logo.append(f" — {model.MODEL_DESCRIPTION}", style="dim italic")

    info_grid = Table.grid(padding=(0, 2))
    info_grid.add_column()
    info_grid.add_column()
    info_grid.add_row(
        f"[bold]Initialized:[/bold] [green]{model.date:%Y-%b-%d %H:%M UTC}[/green]"
        f"  [bold]F{model.step:02d}[/bold]",
        f"[bold]Valid:[/bold] [green]{model.valid_date:%Y-%b-%d %H:%M UTC}[/green]",
    )
    param_str = "  ".join(f"{k}=[cyan]{v}[/cyan]" for k, v in model.params.items())
    info_grid.add_row(param_str, "")

    renderables = [info_grid]

    # ── Remote GRIB Sources ────────────────────────────────────────────
    if grib_srcs:
        grib_table = Table(
            box=box.SIMPLE_HEAD,
            title="[bold]Remote GRIB Sources[/bold]",
            title_justify="left",
        )
        grib_table.add_column("Source", style="bold cyan")
        grib_table.add_column("", justify="center", width=3)  # ✓/✗
        grib_table.add_column("Size", justify="right")
        grib_table.add_column("URL", style="dim", overflow="fold", max_width=70)

        for name, src in grib_srcs.items():
            ind = _indicator(source_known.get(name))
            size = _fmt_size(model._known(src.url).size)
            idx_url = next((u for u in src.index_urls if model._known(u).exists), None)
            url_str = f"[link={src.url}]{src.url}[/link]"
            if idx_url:
                url_str += f" [link={idx_url}]{_index_label(src, idx_url)}[/link]"
            name_str = f"{name}[bold cyan]*[/bold cyan]" if name == found_name else name
            grib_table.add_row(name_str, ind, size, url_str)

        renderables.append(grib_table)

    # ── Remote Directory Sources ───────────────────────────────────────
    if dir_srcs:
        dir_table = Table(
            box=box.SIMPLE_HEAD,
            title="[bold]Remote Directory Sources[/bold]",
            title_justify="left",
        )
        dir_table.add_column("Source", style="bold cyan")
        dir_table.add_column("URL", style="dim", overflow="fold", max_width=70)
        dir_table.add_column("Pattern", style="dim", overflow="fold", max_width=45)
        for name, src in dir_srcs.items():
            pat = src.file_pattern
            pat_display = (pat[:44] + "…") if len(pat) > 45 else pat
            dir_table.add_row(name, f"[link={src.url}]{src.url}[/link]", pat_display)
        renderables.append(dir_table)

    # ── Remote Zarr Sources ────────────────────────────────────────────
    if zarr_srcs:
        zarr_table = Table(
            box=box.SIMPLE_HEAD,
            title="[bold]Remote Zarr Sources[/bold]",
            title_justify="left",
        )
        zarr_table.add_column("Source", style="bold cyan")
        zarr_table.add_column("", justify="center", width=3)
        zarr_table.add_column("URL", style="dim", overflow="fold", max_width=60)
        for name, src in zarr_srcs.items():
            ind = _indicator(source_known.get(name))
            name_str = f"{name}[bold cyan]*[/bold cyan]" if name == found_name else name
            zarr_table.add_row(name_str, ind, f"[link={src.url}]{src.url}[/link]")
        renderables.append(zarr_table)

    # ── Local GRIB Files ───────────────────────────────────────────────
    base = model.local_path
    local_files: list[tuple[Path, str]] = []
    if base.is_file():
        local_files.append((base, "full"))
    if base.parent.exists():
        for p in sorted(base.parent.glob(f"{base.name}__subset-*")):
            local_files.append((p, "subset"))

    loc_table = Table(
        box=box.SIMPLE_HEAD,
        title=f"[bold]Local GRIB Files[/bold]  [dim]{base.parent}[/dim]",
        title_justify="left",
    )
    loc_table.add_column("File", style="yellow")
    loc_table.add_column("Type")
    loc_table.add_column("Size", justify="right")
    if local_files:
        for path, kind in local_files:
            kind_str = (
                "[bold green]full[/bold green]"
                if kind == "full"
                else "[dim]subset[/dim]"
            )
            loc_table.add_row(path.name, kind_str, _fmt_size(path.stat().st_size))
    else:
        loc_table.add_row("[dim]no local files[/dim]", "", "")
    renderables.append(loc_table)

    console.print(
        Panel(
            Group(*renderables),
            title=logo,
            border_style="cyan",
            box=box.ROUNDED,
        )
    )


def rich_panel(model: HerbieModel) -> Panel:
    """Return the short Rich view of a model object."""
    logo = Text()
    logo.append("▌", style="bold red on white")
    logo.append("▌", style="bold blue on #f0ead2")
    logo.append("Herbie", style="bold black on #f0ead2")
    logo.append(f" {model.MODEL_DESCRIPTION}", style="dim italic")

    grid = Table.grid(padding=(0, 2))
    grid.add_column()

    row1 = Text()
    row1.append(model.MODEL_NAME, style="bold cyan")
    row1.append(" • initialized ", style="dim")
    row1.append(f"{model.date:%Y-%b-%d %H:%M UTC}", style="green")
    row1.append(f"  F{model.step:02d}", style="bold bright_green")
    grid.add_row(row1)

    row2 = Text()
    row2.append(model.local_path.name, style="italic yellow")
    row2.append("  •  ", style="dim")
    if model.grib_source:
        row2.append(f"source={model.grib_source}", style="italic #ff9900")
    else:
        row2.append("(source not yet resolved)", style="dim")
    grid.add_row(row2)

    return Panel(
        grid,
        title=logo,
        title_align="left",
        border_style="cyan",
        box=box.ROUNDED,
        padding=(0, 1),
    )


def notebook_html(model: HerbieModel) -> str:
    """Return the notebook view of a model object."""

    # ── Design tokens ──────────────────────────────────────────────────
    def _fmt_size_html(n):
        """Format bytes for HTML display, returns dim dash if None."""
        if n is None:
            return "<span style='color:#ccc'>—</span>"
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.1f} {unit}"
            n /= 1024
        return f"{n:.1f} TB"

    BLUE = "#1565c0"
    BLUE_L = "#e8f0fe"
    BLUE_D = "#0d47a1"  # darker for selected border
    GREY_BG = "#f5f5f5"
    GREY_T = "#888"
    GREEN_BG = "#e6f4ea"
    GREEN_T = "#1a7f37"
    RED_BG = "#fce8e6"
    RED_T = "#c0392b"

    # ── Herbie badge (solid bars, always black text) ───────────────────
    badge = (
        "<span style='"
        "display:inline-flex;align-items:center;"
        "border:1px solid #ccc;border-radius:6px;"
        "padding:2px 8px 2px 6px;margin-right:10px;"
        "font-weight:600;background:white;color:black;"
        "font-size:0.9em;white-space:nowrap'>"
        "<span style='width:5px;height:13px;background:#e53935;"
        "border-radius:1px;margin-right:2px;flex-shrink:0'></span>"
        "<span style='width:5px;height:13px;background:#1565c0;"
        "border-radius:1px;margin-right:6px;flex-shrink:0'></span>"
        "Herbie</span>"
    )

    # ── step widget ─────────────────────────────────────────────────────
    step_widget = (
        f"<span style='display:inline-flex;align-items:center;"
        f"border:1px solid #ccc;border-radius:4px;padding:1px 8px;"
        f"background:#fafafa;font-family:monospace;font-size:0.88em;"
        f"color:#333;min-width:3em;justify-content:center'>"
        f"F{model.step:02d}</span>"
    )

    # ── Parameter section ──────────────────────────────────────────────
    # Stack layout: label on top, pills below, description below that
    params_html = ""
    for pname, pval in model.params.items():
        cfg = model.PARAMS.get(pname, {})
        valid = cfg.get("valid")
        descs = cfg.get("descriptions", {})
        aliases = cfg.get("aliases", {})

        rev_alias: dict = {}
        for alias, canonical in aliases.items():
            rev_alias.setdefault(canonical, []).append(alias)

        if valid:
            # Pill row
            pills = ""
            for opt in valid:
                selected = str(opt) == str(pval)
                desc = descs.get(opt, "")
                tooltip = f' title="{desc}"' if desc else ""
                alias_labels = rev_alias.get(opt, [])
                alias_html = (
                    (
                        f"<div style='font-size:0.68em;opacity:0.6;"
                        f"margin-top:1px;line-height:1'>"
                        f"{', '.join(alias_labels)}</div>"
                    )
                    if alias_labels
                    else ""
                )
                if selected:
                    pill_style = (
                        f"display:inline-flex;flex-direction:column;"
                        f"align-items:center;margin:2px 4px 2px 0;"
                        f"padding:4px 12px;border-radius:14px;"
                        f"background:{BLUE_L};color:{BLUE_D};"
                        f"border:1.5px solid {BLUE};"
                        f"font-size:0.82em;font-weight:700;"
                        f"cursor:default;min-width:2em;text-align:center"
                    )
                else:
                    pill_style = (
                        f"display:inline-flex;flex-direction:column;"
                        f"align-items:center;margin:2px 4px 2px 0;"
                        f"padding:4px 12px;border-radius:14px;"
                        f"background:{GREY_BG};color:{GREY_T};"
                        f"border:1px solid #ddd;"
                        f"font-size:0.82em;font-weight:400;"
                        f"cursor:default;min-width:2em;text-align:center"
                    )
                pills += (
                    f"<span{tooltip} style='{pill_style}'>"
                    f"<span>{opt}</span>{alias_html}</span>"
                )

            sel_desc = descs.get(pval, "")
            desc_html = (
                (
                    f"<div style='font-size:0.78em;color:#666;"
                    f"margin-top:3px;margin-left:2px'>{sel_desc}</div>"
                )
                if sel_desc
                else ""
            )

            params_html += (
                f"<div style='margin-bottom:10px'>"
                f"<div style='font-size:0.82em;font-weight:600;"
                f"color:#444;margin-bottom:3px;text-transform:uppercase;"
                f"letter-spacing:0.04em'>{pname}</div>"
                f"<div style='display:flex;flex-wrap:wrap;align-items:flex-start'>"
                f"{pills}</div>"
                f"{desc_html}"
                f"</div>"
            )
        else:
            # Text-input style for free-form / numeric values
            widget = (
                f"<span style='display:inline-block;border:1px solid #ccc;"
                f"border-radius:4px;padding:2px 10px;background:#fafafa;"
                f"font-family:monospace;font-size:0.88em;color:#333;"
                f"min-width:4em;text-align:center'>{pval}</span>"
            )
            params_html += (
                f"<div style='margin-bottom:10px'>"
                f"<div style='font-size:0.82em;font-weight:600;"
                f"color:#444;margin-bottom:3px;text-transform:uppercase;"
                f"letter-spacing:0.04em'>{pname}</div>"
                f"{widget}</div>"
            )

    # ── Resolved badge ─────────────────────────────────────────────────
    src_name = model.grib_source
    if src_name:
        resolved_badge = (
            f"<span style='background:{GREEN_BG};color:{GREEN_T};"
            f"padding:2px 10px;border-radius:10px;font-size:0.82em;"
            f"font-weight:600;border:1px solid #b7dfbf'>{src_name}</span>"
        )
    else:
        resolved_badge = (
            f"<span style='background:{RED_BG};color:{RED_T};"
            f"padding:2px 10px;border-radius:10px;font-size:0.82em;"
            f"font-weight:600;border:1px solid #f0b4ae'>unresolved</span>"
        )

    # ── Source rows ────────────────────────────────────────────────────
    found_name = model.grib_source
    found_idx = model.idx_source

    source_known: dict[str, bool | None] = {
        n: model._known(s.url).exists for n, s in model.SOURCES.items()
    }

    def _src_indicator(known: bool | None) -> str:
        if known is True:
            return (
                "<span style='color:#1a7f37;font-size:0.9em;margin-right:4px'"
                " title='exists'>&#10003;</span>"
            )
        if known is False:
            return (
                "<span style='color:#c0392b;font-size:0.9em;margin-right:4px'"
                " title='not found'>&#10007;</span>"
            )
        return "<span style='display:inline-block;width:14px'></span>"

    # size helper — shows dash when size is unknown (None)
    def _size_cell(name: str) -> str:
        known = model._known(model.SOURCES[name].url)
        n = known.size
        if known.exists is None:
            return ""  # not yet checked — omit the cell
        txt = _fmt_size_html(n)
        return (
            f"<td style='padding:4px 8px;text-align:right;"
            f"white-space:nowrap;font-size:0.78em;color:#666'>{txt}</td>"
        )

    show_size = any(v is not None for v in source_known.values())
    source_rows_html = ""
    n_sources = len(model.SOURCES)
    for name, src in model.SOURCES.items():
        indicator = _src_indicator(source_known.get(name))
        size_td = _size_cell(name)
        is_active_grib = name == found_name
        is_active_idx = name == found_idx

        # No row background — keep it clean
        row_bg = ""

        # Arrow for active; name+URL styled by resolution state:
        #   active            → bold
        #   checked, exists   → normal
        #   checked, missing  → strikethrough
        #   not yet checked   → italic
        _known = source_known.get(name)  # True | False | None
        arrow = (
            (
                f"<span style='color:{BLUE};margin-right:3px;font-size:0.8em'"
                f" title='Active source — used by inventory, download, xarray'>"
                f"&#9654;</span>"
            )
            if is_active_grib
            else "<span style='display:inline-block;width:14px'></span>"
        )
        if is_active_grib:
            _name_style = "font-size:0.85em;font-weight:700"
            _url_extra = "font-weight:700"
        elif _known is False:
            _name_style = "font-size:0.85em;text-decoration:line-through;color:#aaa"
            _url_extra = "text-decoration:line-through;color:#ccc"
        elif _known is None:
            _name_style = "font-size:0.85em;font-style:italic;color:#999"
            _url_extra = "font-style:italic;opacity:0.55"
        else:
            _name_style = "font-size:0.85em"
            _url_extra = ""
        name_html = f"{arrow}<code style='{_name_style}'>{name}</code>"

        if isinstance(src, GribSource):
            url = src.url
            src_type = "GRIB2" if isinstance(src, GribSource) else "GRIB2/ecCodes"
            # Index link: bold if this source is also the active index source
            found_idx_url = model.idx
            idx_links = ""
            for iurl in src.index_urls:
                suffix = _index_label(src, iurl)
                is_active_this_idx = is_active_idx and found_idx_url == iurl
                if is_active_this_idx:
                    idx_links += (
                        f"<a href='{iurl}' target='_blank' style='"
                        f"font-size:0.78em;font-family:monospace;"
                        f"font-weight:700;color:{BLUE};text-decoration:none'"
                        f" title='Active index source'>{suffix}</a> "
                    )
                else:
                    idx_links += (
                        f"<a href='{iurl}' target='_blank' style='"
                        f"font-size:0.78em;font-family:monospace;"
                        f"color:#999;text-decoration:none'>{suffix}</a> "
                    )
            source_rows_html += (
                f"<tr style='border-bottom:1px solid #e8e8e8;{row_bg}'>"
                f"<td style='padding:4px 4px 4px 8px;white-space:nowrap;width:18px'>{indicator}</td>"
                f"<td style='padding:4px 8px 4px 0;white-space:nowrap;text-align:right'>{name_html}</td>"
                f"<td style='padding:4px 8px;color:#999;font-size:0.8em;white-space:nowrap'>{src_type}</td>"
                f"<td style='padding:4px 8px;word-break:break-all;font-family:monospace;font-size:0.78em'>"
                f"<a href='{url}' target='_blank' style='color:{BLUE};text-decoration:none;{_url_extra}'>{url}</a></td>"
                f"<td style='padding:4px 8px;white-space:nowrap'>{idx_links}</td>"
                f"{size_td}"
                f"</tr>"
            )
        elif isinstance(src, ZarrSource):
            url = src.url
            source_rows_html += (
                f"<tr style='border-bottom:1px solid #e8e8e8;{row_bg}'>"
                f"<td style='padding:4px 4px 4px 8px;white-space:nowrap;width:18px'>{indicator}</td>"
                f"<td style='padding:4px 8px 4px 0;white-space:nowrap;text-align:right'>{name_html}</td>"
                f"<td style='padding:4px 8px;color:#999;font-size:0.8em'>Zarr</td>"
                f"<td style='padding:4px 8px;font-family:monospace;font-size:0.78em' colspan='2'>"
                f"<a href='{url}' target='_blank' style='color:{BLUE};text-decoration:none'>{url}</a></td>"
                f"{size_td}"
                f"</tr>"
            )
        elif isinstance(src, DirectorySource):
            url = src.url
            source_rows_html += (
                f"<tr style='border-bottom:1px solid #e8e8e8;{row_bg}'>"
                f"<td style='padding:4px 4px 4px 8px;white-space:nowrap;width:18px'>{indicator}</td>"
                f"<td style='padding:4px 8px 4px 0;white-space:nowrap;text-align:right'>{name_html}</td>"
                f"<td style='padding:4px 8px;color:#999;font-size:0.8em'>Directory</td>"
                f"<td style='padding:4px 8px;font-family:monospace;font-size:0.78em' colspan='2'>"
                f"<a href='{url}' target='_blank' style='color:{BLUE};text-decoration:none;{_url_extra}'>{url}</a></td>"
                f"{size_td}"
                f"</tr>"
            )

    # ── Local file existence indicator ────────────────────────────
    if model.local_path.is_file():
        local_exists_badge = (
            f"<span style='background:{GREEN_BG};color:{GREEN_T};"
            f"padding:1px 7px;border-radius:10px;font-size:0.8em;"
            f"font-weight:600;border:1px solid #b7dfbf'>✔ exists</span>"
        )
    else:
        local_exists_badge = (
            f"<span style='background:{RED_BG};color:{RED_T};"
            f"padding:1px 7px;border-radius:10px;font-size:0.8em;"
            f"font-weight:600;border:1px solid #f0b4ae'>✘ not on disk</span>"
        )

    # ── Info button + MODEL_WEBSITES modal ───────────────────────────
    # Each HerbieModel instance gets a unique ID so multiple cells
    # in the same notebook don't interfere with each other.
    import hashlib as _hl

    _uid = _hl.md5(f"{id(model)}".encode()).hexdigest()[:8]
    modal_id = f"herbie-modal-{_uid}"
    overlay_id = f"herbie-overlay-{_uid}"

    if model.MODEL_WEBSITES:
        links_html = "".join(
            f"<a href='{url}' target='_blank' style='"
            f"display:block;padding:6px 0;color:{BLUE};"
            f"text-decoration:none;font-size:0.9em'>"
            f"&#8599;&nbsp;{label}</a>"
            for label, url in model.MODEL_WEBSITES.items()
        )
        modal_html = (
            f"<!-- overlay -->"
            f"<div id='{overlay_id}' onclick=\""
            f"document.getElementById('{modal_id}').style.display='none';"
            f"document.getElementById('{overlay_id}').style.display='none'\""
            f" style='display:none;position:fixed;inset:0;z-index:999'></div>"
            f"<!-- modal -->"
            f"<div id='{modal_id}' style='"
            f"display:none;position:absolute;top:2.2em;right:0;"
            f"background:white;color:#111;border:1px solid #ddd;"
            f"border-radius:8px;padding:14px 18px;min-width:220px;"
            f"box-shadow:0 4px 16px rgba(0,0,0,0.15);z-index:1000;"
            f"font-family:sans-serif'>"
            f"<div style='font-weight:700;font-size:0.85em;text-transform:uppercase;"
            f"letter-spacing:0.05em;color:#555;margin-bottom:8px'>Resources</div>"
            f"{links_html}"
            f"</div>"
        )
        info_btn_html = (
            f"<div style='position:relative'>"
            f'<button onclick="'
            f"var m=document.getElementById('{modal_id}');"
            f"var o=document.getElementById('{overlay_id}');"
            f"var show=m.style.display==='none';"
            f"m.style.display=show?'block':'none';"
            f"o.style.display=show?'block':'none'\" "
            f"style='background:none;border:1px solid #ccc;border-radius:50%;"
            f"width:22px;height:22px;cursor:pointer;font-size:0.8em;"
            f"color:#999;display:flex;align-items:center;justify-content:center;"
            f"padding:0;line-height:1' title='Resources & links'>"
            f"&#x2139;"
            f"</button>"
            f"{modal_html}"
            f"</div>"
        )
        modal_html = ""  # already embedded in info_btn_html
    else:
        info_btn_html = ""
        modal_html = ""

    # ── Local files (full + subsets) ──────────────────────────────────
    _base = model.local_path
    _local_files: list[tuple[Path, str]] = []
    if _base.is_file():
        _local_files.append((_base, "full"))
    if _base.parent.exists():
        for _p in sorted(_base.parent.glob(f"{_base.name}__subset-*")):
            _local_files.append((_p, "subset"))

    if _local_files:
        _lrows = ""
        for _p, _kind in _local_files:
            _sz = _fmt_size_html(_p.stat().st_size)
            if _kind == "full":
                _badge = (
                    f"<span style='background:{GREEN_BG};color:{GREEN_T};"
                    f"padding:1px 6px;border-radius:8px;font-size:0.75em;"
                    f"font-weight:600'>full</span>"
                )
            else:
                _badge = "<span style='color:#999;font-size:0.75em'>subset</span>"
            _lrows += (
                f"<tr style='border-bottom:1px solid #f0f0f0'>"
                f"<td style='padding:3px 8px'>{_badge}</td>"
                f"<td style='padding:3px 8px;font-family:monospace;font-size:0.78em;color:#555'>"
                f"{_p.name}</td>"
                f"<td style='padding:3px 8px;text-align:right;font-size:0.78em;color:#666;"
                f"white-space:nowrap'>{_sz}</td>"
                f"</tr>"
            )
        local_files_html = (
            f"<div style='margin-top:8px;font-size:0.82em;font-weight:600;color:#555;"
            f"text-transform:uppercase;letter-spacing:0.05em;margin-bottom:4px'>"
            f"Local files</div>"
            f"<table style='border-collapse:collapse;width:100%;"
            f"border:1px solid #e8e8e8;border-radius:4px'>"
            f"<tbody>{_lrows}</tbody>"
            f"</table>"
        )
    else:
        local_files_html = ""

    sep = "<hr style='border:none;border-top:1px solid #eee;margin:10px 0'>"

    return f"""
    <div style="font-family:sans-serif;border:1px solid #ddd;border-radius:8px;
                padding:14px 16px;max-width:900px;line-height:1.4">

      <!-- Header -->
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px">
        <div style="display:flex;align-items:center">
          {badge}
          <div>
            <span style="font-size:1.2em;font-weight:700">{model.MODEL_NAME}</span>
            <span style="font-size:0.85em;color:#888;margin-left:8px">{model.MODEL_DESCRIPTION}</span>
          </div>
        </div>
        {info_btn_html}
      </div>
      {modal_html}

      <!-- Date / step row -->
      <div style="font-size:0.88em;color:#444;margin-bottom:2px">
        <b>Initialized:</b> {model.date:%Y-%b-%d %H:%M UTC}
        &nbsp;{step_widget}&nbsp;
        <b>Valid:</b> {model.valid_date:%Y-%b-%d %H:%M UTC}
      </div>

      {sep}

      <!-- Parameters -->
      <details open>
        <summary style="cursor:pointer;font-size:0.88em;font-weight:700;
                        color:#555;letter-spacing:0.05em;text-transform:uppercase;
                        margin-bottom:8px;list-style:none">
          &#9654; Parameters
        </summary>
        <div style="padding:6px 0 2px 0">
          {params_html}
        </div>
      </details>

      {sep}

      <!-- Sources -->
      <details open>
        <summary style="cursor:pointer;font-size:0.88em;font-weight:700;
                        color:#555;letter-spacing:0.05em;text-transform:uppercase;
                        margin-bottom:8px;list-style:none">
          &#9654; Sources ({n_sources})
        </summary>
        <div style="font-size:0.88em;margin-bottom:6px">
          <b>Resolved:</b>&nbsp;{resolved_badge}
          &nbsp;&nbsp;
          <b>Local:</b>&nbsp;{local_exists_badge}&nbsp;<code style="font-size:0.85em;font-family:monospace;
          color:#555">{model.local_path}</code>
        </div>
        <table style="border-collapse:collapse;width:100%;
                      border:1px solid #e8e8e8;border-radius:4px">
          <thead>
            <tr style="background:#f8f8f8;border-bottom:2px solid #e0e0e0">
              <th style="padding:5px 4px 5px 8px;width:18px"></th>
              <th style="text-align:right;padding:5px 8px 5px 0;font-size:0.82em;color:#555">Name</th>
              <th style="text-align:left;padding:5px 8px;font-size:0.82em;color:#555">Type</th>
              <th style="text-align:left;padding:5px 8px;font-size:0.82em;color:#555">URL</th>
              <th style="text-align:left;padding:5px 8px;font-size:0.82em;color:#555">Index</th>
              {"<th style='text-align:right;padding:5px 8px;font-size:0.82em;color:#555'>Size</th>" if show_size else ""}
            </tr>
          </thead>
          <tbody>{source_rows_html}</tbody>
        </table>
        {local_files_html}
      </details>

    </div>"""
