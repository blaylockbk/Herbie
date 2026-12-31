# Configuration file for the Sphinx documentation builder.
#
# This file only contains a selection of the most common options. For a full
# list see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# ======================================================================
# ---- Path setup ------------------------------------------------------

# If extensions (or modules to document with autodoc) are in another directory,
# add these directories to sys.path here. If the directory is relative to the
# documentation root, use os.path.abspath to make it absolute, like shown here.
#
import os
import re
import sys
import datetime
from pathlib import Path

import pydata_sphinx_theme

import herbie  # Required to get herbie version

# Load these now, for the accessor to be documented: autodoc replaces xarray and
# pandas by stand-ins (autodoc_mock_imports) when it imports a module itself.
import herbie.accessors
import herbie.fast
import herbie.latest

sys.path.insert(0, os.path.abspath("../.."))

_docs = Path(__file__).parent

# The full version, including alpha/beta/rc/post tags
release = herbie.__version__

# The version, excluding alpha/beat/rc/tags
version = ".".join([str(i) for i in herbie.__version_tuple__])

# ======================================================================
# ---- Project information ---------------------------------------------
utc_now = datetime.datetime.now(datetime.UTC).strftime("%H:%M UTC %d %b %Y")

project = "Herbie"
author = "Brian K. Blaylock"
copyright = f"{datetime.datetime.now(datetime.UTC).strftime('%Y')}, {author}.    ♻ Updated: {utc_now}"

# ======================================================================
# ---- General configuration -------------------------------------------

# Add any Sphinx extension module names here, as strings. They can be
# extensions coming with Sphinx (named 'sphinx.ext.*') or your custom
# ones.
extensions = [
    "nbsphinx",
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.autosectionlabel",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx_copybutton",
    "sphinx.ext.todo",
    "sphinx_design",
    "autodocsumm",
    "sphinx_markdown_tables",
    "myst_parser",
    "notfound.extension",  # Lets 404.rst find its images and styles at any address
    "sphinxcontrib.mermaid",
]

autosummary_generate = True  # Turn on sphinx.ext.autosummary

# MyST Docs: https://myst-parser.readthedocs.io/en/latest/syntax/optional.html
myst_enable_extensions = [
    "linkify",  # Autodetects URL links in Markdown files
]

# Set up mapping for other projects' docs
intersphinx_mapping = {
    "metpy": ("https://unidata.github.io/MetPy/latest/", None),
    "pint": ("https://pint.readthedocs.io/en/stable/", None),
    "matplotlib": ("https://matplotlib.org/", None),
    "python": ("https://docs.python.org/3/", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "scipy": ("https://docs.scipy.org/doc/scipy/reference/", None),
    "xarray": ("https://xarray.pydata.org/en/stable/", None),
}

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

# Add any paths that contain templates here, relative to this directory.
templates_path = ["_templates"]

# Pages about v2 have headings such as "Download" that other pages have as well.
# Nothing links to these headings by name.
suppress_warnings = [
    f"autosectionlabel.{page.relative_to(_docs).with_suffix('').as_posix()}"
    for page in (_docs / "v2").rglob("*.*")
]

# List of patterns, relative to source directory, that match files and
# directories to ignore when looking for source files.
# This pattern also affects html_static_path and html_extra_path.
exclude_patterns = [
    "_build",
    "Thumbs.db",
    ".DS_Store",
    ".ipynb_checkpoints",
    ".vscode",
    # Notes for developers
    "v2/next_prompt.md",
    "v2/CHANGELOG.md",
]

# ======================================================================
# ---- Options for HTML output -----------------------------------------

# The theme to use for HTML and HTML Help pages.  See the documentation for
# a list of builtin themes.
#
html_theme = "pydata_sphinx_theme"
html_favicon = "_static/logo_v2/icon-option-2.svg"

html_theme_options = {
    "external_links": [
        {
            "name": "SynopticPy",
            "url": "https://synopticpy.readthedocs.io/",
        },
        {
            "name": "GOES-2-go",
            "url": "https://goes2go.readthedocs.io/",
        },
    ],
    "header_links_before_dropdown": 4,
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/blaylockbk/Herbie",
            "icon": "fa-brands fa-github",
        },
        {
            "name": "PyPI",
            "url": "https://pypi.org/project/herbie-data",
            "icon": "fa-custom fa-pypi",
        },
    ],
    "logo": {
        "image_light": "_static/logo_v2/herbie-light-mode.svg",
        "image_dark": "_static/logo_v2/herbie-dark-mode.svg",
    },
    "use_edit_page_button": True,
    "show_toc_level": 1,
    "navbar_align": "left",
    "show_version_warning_banner": True,
    "navbar_center": ["navbar-nav"],
    "footer_start": ["copyright"],
    "footer_center": ["sphinx-version"],
    "announcement": (
        "🚧 <b>Herbie v2</b> is in active development — a redesigned API with "
        "Polars, Rich, and a cleaner model interface. "
        "<a href='/en/stable/v2/index.html'>See the v2 preview docs →</a>"
    ),
}

html_sidebars = {}


html_context = {
    "github_user": "blaylockbk",
    "github_repo": "Herbie",
    "github_version": "main",  # Make changes to the main branch
    "doc_path": "docs",
}

# Add any paths that contain custom static files (such as style sheets) here,
# relative to this directory. They are copied after the builtin static files,
# so a file named "default.css" will overwrite the builtin "default.css".
html_static_path = ["_static", "../images"]
html_css_files = ["css/brian_style.css"]

# Copied to the top folder of the website: /en/latest/llms.txt. Read the Docs also
# shows the one of the default version at https://herbie.readthedocs.io/llms.txt
html_extra_path = ["llms.txt"]
html_js_files = []
todo_include_todos = True

# ======================================================================
# ---- Options for autosummary/autodoc output --------------------------

# Set autodoc defaults
autodoc_default_options = {
    "autosummary": True,  # Include a members "table of contents"
    "members": True,  # Document all functions/members
    "special-members": "__init__",
}

# Sections of the docstrings of v2 models that napoleon does not know.
napoleon_custom_sections = ["Products", "Product table", "Sources"]

autodoc_mock_imports = [
    "xesmf",
    "numpy",
    "matplotlib",
    "pandas",
    "xarray",
    "cartopy",
    "cfgrib",
    "imageio",
    "siphon",
]


# The docstrings of the v2 models list the values of an option like this:
#
#     ``'sfc'``   Surface fields
#     ``'prs'``   Pressure levels
#
# That is easy to read in an editor, but reStructuredText would make one
# paragraph of it. This makes each value a line of its own.
def _one_line_per_option(app, what, name, obj, options, lines):
    if not name.startswith("herbie.v2"):
        return
    # One or more values, at least two spaces, and the description.
    option = re.compile(r"(\s*)(``'[^`]*'``(?:, ``'[^`]*'``)*\s{2,}\S.*)")
    indent = None  # of the list that this line is in
    for i, line in enumerate(lines):
        if match := option.fullmatch(line):
            indent = match[1]
            lines[i] = f"{indent}| {match[2]}"
        elif indent is not None:
            if line.strip() and line.startswith(indent):  # more of the description
                lines[i] = f"{indent}  {line.strip()}"
            else:
                indent = None


def _shorten_long_literals(app, what, name, obj, options, signature, returns):
    """Show only the first values of an option that has very many."""

    def shorten(match):
        values = match[1].split(", ")
        if len(values) <= 12:
            return match[0]
        return f"Literal[{', '.join(values[:4])}, ...]"

    if signature:
        signature = re.sub(r"Literal\[([^\]]*)\]", shorten, signature)
    return signature, returns


def setup(app):
    # Before napoleon, which has the default priority of 500.
    app.connect("autodoc-process-docstring", _one_line_per_option, priority=400)
    app.connect("autodoc-process-signature", _shorten_long_literals)
