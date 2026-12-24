"""Model templates build the file names found on the servers in Dec 2026."""

from __future__ import annotations

import pytest

from herbie.v2 import AIFS, GEFS, HGEFS, GFSWave

phase4 = pytest.mark.xfail(reason="fixed in phase 4 (model coverage)")
RUN = "2026-12-22 12:00"


@phase4
def test_gefs_products_that_do_not_exist_yet_are_refused():
    """Never return a different product from the one requested."""
    with pytest.raises(ValueError, match="wave"):
        GEFS("2018-01-01", product="wave")


@phase4
def test_gefs_half_degree_chemistry():
    """``chem.5`` is the 0.5 degree file, not the 0.25 degree one."""
    url = GEFS(RUN, step=6, product="chem.5").SOURCES["aws"].url
    assert url.endswith("/chem/pgrb2ap5/gefs.chem.t12z.a3d_0p50.f006.grib2")


@phase4
def test_aifs_ensemble_directory():
    """The AIFS ensemble is published under ``aifs-ens``."""
    url = AIFS(RUN, step=6, product="enfo").SOURCES["google"].url
    assert "/aifs-ens/0p25/enfo/" in url


@phase4
@pytest.mark.parametrize(
    ("product", "name"),
    [
        ("global.0p16", "gfswave.t12z.global.0p16.f006.grib2"),
        ("global.0p25", "gfswave.t12z.global.0p25.f006.grib2"),
        ("arctic.9km", "gfswave.t12z.arctic.9km.f006.grib2"),
    ],
)
def test_gfs_wave_names(product, name):
    """GFS-Wave names have no extra suffix."""
    assert GFSWave(RUN, step=6, product=product).SOURCES["aws"].url.endswith(name)


@phase4
def test_hgefs_index_name():
    """The index is the GRIB name plus ``.idx``, with one ``.grib2``."""
    source = next(iter(HGEFS(RUN, step=6).SOURCES.values()))
    assert all(".grib2.grib2" not in url for url in source.index_urls)
