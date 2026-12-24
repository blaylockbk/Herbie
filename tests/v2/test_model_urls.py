"""Model templates build the file names found on the servers in Dec 2026."""

from __future__ import annotations

import pytest

from herbie.v2 import AIFS, AIGEFS, GEFS, HGEFS, URMA, GFSWave, RAPHistorical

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


@pytest.mark.parametrize("member", ["pf", "cf"])
def test_aifs_ensemble(member):
    """The AIFS ensemble and its control run are under ``aifs-ens``."""
    url = AIFS(RUN, step=6, product="enfo", member=member).SOURCES["google"].url
    assert url.endswith(f"/aifs-ens/0p25/enfo/20261222120000-6h-enfo-{member}.grib2")
    assert AIFS(RUN, product="enfo").params["member"] == "pf"
    with pytest.raises(ValueError, match="enfo"):
        AIFS(RUN, member=member)


@pytest.mark.parametrize(
    ("member", "path"),
    [
        (0, "mem000/model/atmos/grib2/aigefs.t12z.sfc.f006.grib2"),
        (30, "mem030/model/atmos/grib2/aigefs.t12z.sfc.f006.grib2"),
        ("mean", "ensstat/products/atmos/grib2/aigefs.t12z.sfc.avg.f006.grib2"),
    ],
)
def test_aigefs_members_and_statistics(member, path):
    """Members and ensemble statistics are in different folders."""
    url = AIGEFS(RUN, step=6, member=member).SOURCES["nomads"].url
    assert url.endswith(f"aigefs.20261222/12/{path}")


@pytest.mark.parametrize(
    ("date", "options", "name"),
    [
        (RUN, {"domain": "hawaii"}, "hiurma.t12z.2dvaranl_ndfd.grb2"),
        (RUN, {"product": "pcp_06h"}, "urma2p5.2026122212.pcp_06h.wexp.grb2"),
        (
            RUN,
            {"product": "pcp_01h", "pcp_type": "mask"},
            "urma2p5.2026122212.pcp_01h.mask.grb2",
        ),
        ("2026-12-22 08:00", {"product": "minRH"}, "urma2p5.t08z.minRH_ndfd.grb2_wexp"),
        ("2026-12-22 20:00", {"product": "maxRH"}, "urma2p5.t20z.maxRH_ndfd.grb2_wexp"),
    ],
)
def test_urma_names(date, options, name):
    """URMA names differ by product and domain."""
    assert URMA(date, **options).SOURCES["aws"].url.endswith("/" + name)


@pytest.mark.parametrize(
    ("date", "grid", "grib", "index"),
    [
        ("2026-12-02 04:00", "130", "rap-130-13km/{}/rap_130_{}.grb2", ".grb2.inv"),
        ("2020-01-01 00:00", "252", "historical/{}/rap_252_{}.grb2", ".inv"),
        ("2012-03-15 00:00", "252", "historical/{}/ruc2anl_252_{}.grb2", ".inv"),
        ("2010-01-01 00:00", "252", "historical/{}/ruc2anl_252_{}.grb", ".inv"),
        ("2010-01-01 00:00", "130", "historical/{}/ruc2anl_130_{}.grb2", ".inv"),
    ],
)
def test_rap_archive_layouts(date, grid, grib, index):
    """NCEI names its files and indexes differently in each period."""
    model = RAPHistorical(date, grid=grid)
    day = f"{model.date:%Y%m%d}"
    path = grib.format(f"analysis/{day[:6]}/{day}", f"{day}_{model.date:%H%M}_000")
    source = model.SOURCES["ncei"]
    assert source.url.endswith("/oa/prod-model/rapid-refresh/access/" + path)
    assert source.index_urls == [source.url.rpartition(".")[0] + index]


def test_different_grids_never_share_a_local_file():
    """A cached 20 km file must not be returned for a 13 km request."""
    paths = {RAPHistorical("2010-01-01", grid=g).local_path for g in ("130", "252")}
    assert len(paths) == 2


def test_urma_products_that_do_not_exist():
    """Impossible combinations are refused with the reason."""
    with pytest.raises(ValueError, match="conus"):
        URMA(RUN, product="pcp_01h", domain="alaska")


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


def test_hgefs_index_name():
    """The index is the GRIB name plus ``.idx``, with one ``.grib2``."""
    source = next(iter(HGEFS(RUN, step=6).SOURCES.values()))
    assert all(".grib2.grib2" not in url for url in source.index_urls)
