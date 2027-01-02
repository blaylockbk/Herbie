"""Model templates build the file names found on the servers in Dec 2026."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from herbie.v2 import (
    AICON,
    AIFS,
    AIGEFS,
    AQM,
    AROME,
    AROME_OM,
    ARPEGE,
    CCPA,
    CDAS,
    CFS,
    CIP,
    CMCE,
    DAFS,
    ERA5,
    ETSS,
    FENS,
    GALWEM,
    GDAS,
    GDPS,
    GEFS,
    GEFS_BC,
    GFS,
    GLWU,
    GTGN,
    HAFSA,
    HAFSB,
    HGEFS,
    HIRESW,
    HMON,
    HRDPS,
    HRRR,
    HWRF,
    ICON,
    IFS,
    LAMP,
    MFWAM,
    MRMS,
    NAEFS,
    NAM,
    NAVGEM,
    NBM,
    NLDAS,
    NSST,
    NWPS,
    PETSS,
    RDPS,
    REFS,
    RRFS,
    RTMA,
    RTMA_RU,
    RTOFS,
    STOFS2D,
    STOFS3D,
    UKV,
    URMA,
    UVI,
    CORe,
    DataNotFoundError,
    Dust,
    FENSWave,
    FourCastNetGFS,
    GDASWave,
    GEFSReforecast,
    GEFSWaveReforecast,
    GFSWave,
    GraphCastGFS,
    HRRRCast,
    RAPHistorical,
    RRFSFireWx,
    SeaIce,
    Smoke,
    SourceUnavailableError,
    SPCPost,
    StageIV,
    UKMOGlobal,
)
from herbie.v2._base import spans
from herbie.v2._hosts import NOMADS
from herbie.v2._http import is_slow
from herbie.v2.models import hurricane

RUN = "2026-12-22 12:00"


def test_gefs_products_that_do_not_exist_yet_are_refused():
    """Never return a different product from the one requested."""
    with pytest.raises(ValueError, match="wave"):
        GEFS("2018-01-01", product="wave")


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
    ("member", "name"),
    [(None, "m00"), (17, "m17"), ("mean", "avg"), ("spread", "spr"), ("prob", "prob")],
)
def test_hrrrcast_members_and_statistics(member, name):
    """All members and statistics of a run are in one folder."""
    url = HRRRCast("2026-12-30 06:00", step=6, member=member).SOURCES["aws"].url
    assert url == (
        "https://noaa-gsl-experimental-pds.s3.amazonaws.com/"
        f"HRRRCast/20261230/06/hrrrcast.{name}.t06z.pgrb2.f06"
    )


def test_hrrrcast_schedule():
    """Every sixth run is longer, and old runs are deleted from the server."""
    assert HRRRCast("2026-12-30 18:00").steps == list(range(49))
    assert HRRRCast("2026-12-30 19:00").steps == list(range(19))
    now = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    gone = "The server only keeps the last two days of HRRRCast."
    assert gone in HRRRCast(now - timedelta(days=3))._reasons()
    assert not HRRRCast(now - timedelta(hours=8))._reasons()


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
        (
            "2026-12-22 08:00",
            {"product": "minRH", "domain": "alaska"},
            "akurma.t08z.minRH_ndfd_3p0.grb2",
        ),
        (
            RUN,
            {"product": "pcp_06h", "domain": "alaska"},
            "akurma.20261222/pcpurma_ak.2026122212.06h.grb2",
        ),
        (
            RUN,
            {"product": "pcp_01h", "domain": "puertorico"},
            "prurma.20261222/pcpurma_pr.2026122212.01h.grb2",
        ),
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


@pytest.mark.parametrize(
    ("date", "product", "grib", "index"),
    [
        (
            "2010-01-15 06:00",
            "pgrb2.1p00",
            "/historical/analysis/201001/20100115/gfsanl_3_20100115_0600_003.grb",
            "/historical/analysis/201001/20100115/gfsanl_3_20100115_0600_003.inv",
        ),
        (
            "2017-04-10",
            "pgrb2.1p00",
            "/historical/analysis/201704/20170410/gfsanl_3_20170410_0000_003.grb2",
            "/historical/analysis/201704/20170410/gfsanl_3_20170410_0000_003.inv",
        ),
        (
            "2015-01-15",
            "pgrb2.0p50",
            "/historical/analysis/201501/20150115/gfsanl_4_20150115_0000_003.grb2",
            "/historical/analysis/201501/20150115/gfsanl_4_20150115_0000_003.inv",
        ),
        (
            "2020-06-15 06:00",
            "pgrb2.0p50",
            "/grid-004-0.5-degree/analysis/202006/20200615/gfs_4_20200615_0600_003.grb2",
            "/gfs_4_20200615_0600_003.grb2.inv",
        ),
        (
            "2020-12-15",
            "pgrb2.1p00",
            "/grid-003-1.0-degree/analysis/202012/20201215/gfs_3_20201215_0000_003.grb2",
            "/gfs_3_20201215_0000_003.grb2.inv",
        ),
    ],
)
def test_gfs_at_ncei(date, product, grib, index):
    """NCEI has the runs before 2021, with other names in each period."""
    source = GFS(date, step=3, product=product).SOURCES["ncei"]
    assert source.url.endswith(grib)
    assert source.index_urls[0].endswith(index)


def test_gfs_at_ncei_only_has_the_start_of_older_runs():
    """No address is made up for files that NCEI does not have."""
    assert "ncei" not in GFS("2020-06-15", step=9, product="pgrb2.0p50").SOURCES
    assert "ncei" not in GFS("2020-06-15", step=3).SOURCES
    assert "ncei" not in GFS("2021-01-01", step=3, product="pgrb2.0p50").SOURCES


@pytest.mark.parametrize(
    ("date", "step", "product", "name"),
    [
        ("2010-06-01 06:00", 3, "1p00", "/06/gdas1.t06z.pgrbf03.grib2"),
        ("2015-01-13", 0, "anl", "/00/gdas1.t00z.pgrbanl.grib2"),
        ("2015-01-15", 0, "anl", "/00/gdas1.t00z.pgrb2.1p00.anl"),
        ("2015-01-15", 9, "sflux", "/00/gdas1.t00z.sfluxgrbf09.grib2"),
        ("2017-07-19 06:00", 6, "0p25", "/06/gdas1.t06z.pgrb2.0p25.f006"),
        ("2017-07-19 12:00", 6, "0p25", "/12/gdas.t12z.pgrb2.0p25.f006"),
        ("2019-01-01", 3, "sflux", "/00/gdas.t00z.sfluxgrbf03.grib2"),
        ("2019-06-15", 3, "sflux", "/00/gdas.t00z.sfluxgrbf003.grib2"),
        (RUN, 0, "anl", "/12/atmos/gdas.t12z.pgrb2.1p00.anl"),
    ],
)
def test_older_names_of_gdas(date, step, product, name):
    """AWS has GDAS since 2008, and the names changed several times."""
    H = GDAS(date, step=step, product=product)
    assert H.SOURCES["aws"].url.endswith(name)
    assert step in H.steps


@pytest.mark.parametrize(
    ("options", "name"),
    [
        ({}, "pgrbh00"),
        ({"step": 9, "grid": "l"}, "pgrbl09"),
        ({"product": "pgrb.anl"}, "pgrbhanl"),
        ({"product": "pgrb.anl", "grid": "f"}, "pgrbanl"),
        ({"product": "ocngrb"}, "ocngrbh01"),
        ({"product": "ocngrb.mean", "grid": "f"}, "ocngrbf06m"),
        ({"product": "sfluxgrb", "step": 6}, "sfluxgrbf06"),
        ({"product": "splgrb"}, "splgrbf06"),
        ({"product": "splgrb.anl", "grid": "l"}, "splgrblanl"),
    ],
)
def test_cdas_names(options, name):
    """The grid is one letter, which is missing for the analysis on the full grid."""
    url = CDAS(RUN, **options).SOURCES["aws"].url
    assert url.endswith(f"/cdas.20261222/cdas1.t12z.{name}.grib2")


def test_analyses_have_no_lead_time():
    """There is one analysis per run, so a later step would be a mistake."""
    for model, product in ((GFS, "anl"), (GDAS, "anl"), (CDAS, "pgrb.anl")):
        with pytest.raises(ValueError, match="without lead times"):
            model(RUN, step=6, product=product)


def test_downscaling_vectors_are_for_the_whole_run():
    """They have no lead time in their name, and exist for the regions only."""
    H = NAEFS(RUN, product="dv", grid="alaska")
    url = H.SOURCES["nomads"].url
    assert url.endswith("/naefs.20261222/12/ndgd_gb2/dvrtma.t12z.alaska_3p0.grib2")
    assert (H.step, H.steps) == (0, None)
    assert NAEFS(RUN).step == 3


def test_mrms_copy_on_google():
    """Google has the files of AWS, and is asked last."""
    H = MRMS("2024-05-07 01:00", product="RadarOnly_QPE_01H")
    assert list(H.SOURCES) == ["aws", "ncep", "google"]
    path = H.SOURCES["aws"].url.partition(".com/")[2]
    assert H.SOURCES["google"].url.endswith(f".com/noaa-mrms/{path}")


def test_nbm_had_other_names_before_version_4():
    """The names changed on 29 September 2020, between 11 and 12 UTC."""
    old = NBM("2020-09-29 11:00", step=24).SOURCES["aws"]
    new = NBM("2020-09-29 12:00", step=24).SOURCES["aws"]
    assert old.url.endswith("/blend.20200929/11/grib2/blend.t11z.master.f024.co.grib2")
    assert not old.index_urls
    assert new.url.endswith("/blend.20200929/12/core/blend.t12z.core.f024.co.grib2")
    assert new.index_urls


def test_gefs_wave_probabilities():
    """The chance of high waves is a file next to those of the members."""
    url = GEFS(RUN, step=6, product="wave", member="prob").SOURCES["aws"].url
    assert url.endswith("/wave/gridded/gefs.wave.t12z.prob.global.0p25.f006.grib2")
    with pytest.raises(ValueError, match="only exists for product='wave'"):
        GEFS(RUN, member="prob")


def test_smoke_on_nomads():
    """NOMADS has the same files as AWS with other names, since they are from the RAP."""
    H = Smoke("2026-12-28 03:00")
    assert H.SOURCES["nomads"].url.endswith(
        "/rap/prod/rap.20261228/rap_smokeCS.t03z.sfc.1hr_227.grib2"
    )
    assert list(Smoke("2021-07-15 06:00").SOURCES) == ["aws"]


@pytest.mark.parametrize("model", [CFS, GEFS, GFS, GFSWave, NBM])
def test_copies_on_other_clouds(model):
    """The copies on Google and Azure have the same path as those on AWS."""
    sources = model(RUN, step=6).SOURCES
    path = sources["aws"].url.partition(".com/")[2]
    assert sources["google"].url.endswith(path)
    assert model is NBM or sources["azure"].url.endswith(path)


def test_gfs_at_ncar():
    """NCAR has GFS files since 2015, with other names and without an index."""
    source = GFS("2016-01-15", step=6).SOURCES["ncar_gdex"]
    assert source.url == (
        "https://data.gdex.ucar.edu/d084001/2016/20160115/gfs.0p25.2016011500.f006.grib2"
    )
    assert not source.index_urls
    assert is_slow(source.url), "many small requests make this server stall"
    assert "ncar_gdex" not in GFS("2016-01-15", step=6, product="pgrb2.0p50").SOURCES


def test_hgefs_index_name():
    """The index is the GRIB name plus ``.idx``, with one ``.grib2``."""
    source = next(iter(HGEFS(RUN, step=6).SOURCES.values()))
    assert all(".grib2.grib2" not in url for url in source.index_urls)


@pytest.mark.parametrize(
    ("model", "name"),
    [
        (
            GFS(RUN, product="pgrb2b.0p25.anl"),
            "/gfs.20261222/12/atmos/gfs.t12z.pgrb2b.0p25.anl",
        ),
        (
            GFS(RUN, step=6, product="goessimpgrb2.grd221"),
            "/gfs.20261222/12/atmos/gfs.t12z.goessimpgrb2f006.grd221",
        ),
        (
            GEFS_BC(RUN, step=24, product="pqpf_24h_raw"),
            "/gefs.20261222/12/prcp_gb2/gepqpf.t12z.pgrb2a.0p50.24hf024",
        ),
        (
            GEFS_BC(RUN, product="qpf_anv"),
            "/gefs.20261222/12/prcp_bc_gb2/geprcp.t12z.pgrb2a.0p50.anvf024",
        ),
        (
            GEFS_BC(RUN, product="qpf_efi"),
            "/gefs.20261222/12/prcp_bc_gb2/geprcp.t12z.pgrb2a.0p50.efif024",
        ),
        (
            SPCPost(RUN, step=4, lag=6),
            "/spc_post.20261222/grefs/spc_post.t12z.grefs_06.4hr.f004.grib2",
        ),
        (
            SPCPost(RUN, step=24, product="grefs_day", lag=6),
            "/spc_post.20261222/grefs/spc_post.t12z.grefs_06.20hr.f024.grib2",
        ),
        (
            SPCPost("2026-12-22", step=36, product="grefs_day", lag=6),
            "/spc_post.20261222/grefs/spc_post.t00z.grefs_18.24hr.f036.grib2",
        ),
        (
            URMA(RUN, product="snow_24h"),
            "/pcpurma.20261222/snowfall_wexp.2026122212.24h.grb2",
        ),
        (
            GFS(RUN, step=6, product="goes"),
            "/12/atmos/gfs.t12z.goessimpgrb2.0p25.f006",
        ),
        (
            RTMA(RUN, product="rqi"),
            "/rtma2p5.20261222/rqirtma.2026122212.grb2",
        ),
        (
            NBM(RUN, step=6, product="global"),
            "/core/blend.t12z.core.f006.global.grib2",
        ),
        (
            NAM("2026-10-15", step=6, product="awak3d"),
            "/nam.20261015/nam.t00z.awak3d06.tm00.grib2",
        ),
        (
            HIRESW(RUN, step=6, product="fv3_5km"),
            "/hiresw.20261222/hiresw.t12z.fv3_5km.f06.guam.grib2",
        ),
        (
            RRFS(RUN, step=6, product="2dfld_awipsubset"),
            "/rrfs.t12z.2dfld_awipsubset.3km.f006.na.grib2",
        ),
        (
            HAFSA("2026-09-15", step=6, storm="14e"),
            "/hfsa/20260915/00/14e.2026091500.hfsa.storm.atm.f006.grb2",
        ),
        (
            HAFSA("2026-09-15", step=6, storm="14e", product="ww3"),
            "/hfsa/20260915/00/14e.2026091500.hfsa.ww3.grb2",
        ),
        (
            IFS(RUN, product="enfo-ep", level_type="pl"),
            "/ifs/0p1/enfo/20261222120000-240h-enfo-ep-pl.grib2",
        ),
        (
            IFS(RUN, step=360, product="waef-ep", resolution="0p25"),
            "/ifs/0p25/waef/20261222120000-360h-waef-ep.grib2",
        ),
        (
            IFS("2026-05-01 06:00", step=6, product="scda"),
            "/ifs/0p25/scda/20260501060000-6h-scda-fc.grib2",
        ),
        (
            IFS(RUN, step=6, product="scwv"),
            "/ifs/0p1/wave/20261222120000-6h-wave-fc-sfc.grib2",
        ),
        (
            AIFS(RUN, step=6, product="wave"),
            "/aifs-single/0p25/wave/20261222120000-6h-wave-fc.grib2",
        ),
        (
            AIFS(RUN, step=6, product="waef", member="cf"),
            "/aifs-ens/0p25/waef/20261222120000-6h-waef-cf.grib2",
        ),
        (
            AIFS(RUN, product="enfo-ep"),
            "/aifs-ens/0p25/enfo/20261222120000-240h-enfo-ep.grib2",
        ),
        (
            GDASWave(RUN, step=6, product="arctic"),
            "/gdas.20261222/12/wave/gridded/gdaswave.t12z.arctic.9km.f006.grib2",
        ),
        (
            GEFSReforecast("2017-08-23", variable="apcp_sfc", days="10-35", member=10),
            "/reforecast/2017/2017082300/p10/Days:10-35/apcp_sfc_2017082300_p10.grib2",
        ),
        (
            GraphCastGFS("2024-06-15"),
            "/00/forecasts_13_levels/graphcastgfs.t00z.pgrb2.0p25.f006",
        ),
        (
            FourCastNetGFS("2026-02-01"),
            "/fcngfs.20260201/00/fcngfs.t00z.pgrb2.0p25.f000",
        ),
        (
            NAEFS(RUN, member="10pt"),
            "/naefs.20261222/12/pgrb2ap5_bc/naefs_ge10pt.t12z.pgrb2a.0p50_bcf003",
        ),
        (
            NAEFS(RUN, member="mean", grid="conus"),
            "/12/ndgd_gb2/naefs.t12z.geavg.f003.conus_ext_2p5.grib2",
        ),
        (
            NAEFS(RUN, product="efi"),
            "/pgrb2ap5_an/naefs_geefi.t12z.pgrb2a.0p50_bcf003",
        ),
        (
            GEFS_BC(RUN, step=6, member=7),
            "/gefs.20261222/12/pgrb2ap5_bc/gep07.t12z.pgrb2a.0p50_bcf006",
        ),
        (
            GEFS_BC(RUN, product="pqpf_24h", grid="conus"),
            "/ndgd_prcp_gb2/gepqpf.t12z.ndgd2p5_conus.24hf024.gb2",
        ),
        (
            GEFS_BC(RUN, product="qpf_06h"),
            "/prcp_bc_gb2/geprcp.t12z.pgrb2a.0p50.bc_06hf006",
        ),
        (
            CMCE(RUN, step=6),
            "/cmce.20261222/12/pgrb2ap5/cmc_gec00.t12z.pgrb2a.0p50.f006",
        ),
        (
            CMCE(RUN, step=6, product="bc", member=3),
            "/2026122212_CMC_naefsbc_hr_latlon0p5x0p5_P006_003.grib2",
        ),
        (
            FENS(RUN, step=6, member=3),
            "/pgrb2ap5/ENSEMBLE.halfDegree.MET.fcst_et003.006.2026122212",
        ),
        (
            FENS(RUN, step=6, grid="1p00"),
            "/pgrb2a/ENSEMBLE.MET.fcst_et000.006.2026122212",
        ),
        (GALWEM(RUN, step=6), "/557ww.20261222/GLOBAL.grib2.2026122212.0006"),
        (
            CORe("2026-12-22 03:00"),
            "/core.20261222/00/post/nceppost/core.t03z.pgb.ensmean.anl.grib2",
        ),
        (
            CORe("2026-12-22", product="flx", member=12),
            "/core.20261221/18/post/flx/core.t00z.flx.mem012.grib2",
        ),
        (
            CORe("2026-12-22 06:00", product="spgb", member="stats"),
            "/core.20261222/00/post/spost_stats/core.t06z.spgb.ensstats.grib2",
        ),
        (
            RTMA(RUN, domain="puertorico"),
            "/prrtma.20261222/prrtma.t12z.2dvaranl_ndfd.grb2",
        ),
        (
            RTMA(RUN, domain="alaska"),
            "/akrtma.20261222/akrtma.t12z.2dvaranl_ndfd_3p0.grb2",
        ),
        (
            RTMA_RU("2026-12-22 12:15"),
            "/rtma2p5_ru.20261222/rtma2p5_ru.t1215z.2dvaranl_ndfd.grb2",
        ),
        (GDPS(RUN, step=6), "/20261222/WXO-DD/model_gdps/15km/12/006/"),
        (RDPS(RUN, step=6), "/20261222/WXO-DD/model_rdps/10km/12/006/"),
        (HRDPS(RUN, step=6), "/WXO-DD/model_hrdps/continental/2.5km/12/006/"),
        (
            HWRF(RUN, step=6, storm="zita08p"),
            "/hwrf.20261222/12/zita08p.2026122212.hwrfprs.storm.0p015.f006.grb2",
        ),
        (
            HWRF(RUN, storm="zita08p", product="swath"),
            "/hwrf.20261222/12/zita08p.2026122212.swath.grb2",
        ),
        (
            HWRF(RUN, storm="zita08p", product="ww3"),
            "/hwrf.20261222/12/zita08p.2026122212.ww3.grb2",
        ),
        (
            HMON(RUN, step=6, storm="zita08p"),
            "/hmon.20261222/12/zita08p.2026122212.hmonprs.d3.0p02.f006.grb2",
        ),
        (
            AQM(RUN, bias_corrected=True, product="max_8hr_o3"),
            "/AQMv7/CS/20261222/12/aqm.t12z.max_8hr_o3_bc.20261222.227.grib2",
        ),
        (
            AQM("2020-06-15 06:00"),
            "/AQMv5/CS/20200615/06/aqm.t06z.ave_1hr_o3.20200615.227.grib2",
        ),
        (
            Smoke("2021-07-15 06:00"),
            "/HYSPLIT_Smoke/CS/20210715/06/hsp.t06z.ave_1hr_SfcSmoke.20210715.227.grib2",
        ),
        (
            Smoke("2026-12-20 03:00", domain="alaska", product="column"),
            "/RAP_Smoke/AK/20261220/03/rap.t03z.1hr_ColSmoke.20261220.198.grib2",
        ),
        (
            Dust(RUN),
            "/HYSPLIT_Dust/CS/20261222/12/hsp.t12z.ave_1hr_SfcDust.20261222.227.grib2",
        ),
        (
            Dust(RUN, grid="latlon", product="column"),
            "/hysplit/prod/dustcs.20261222/dustcs.t12z.pbl.1hr.grib2",
        ),
        (
            LAMP("2026-12-22 12:30", step=3),
            "/glmp.20261222/glmp.t1230z.hourly.f003.co.grib2",
        ),
        (
            LAMP("2026-12-22 12:15", step=2, product="subh", minute=45),
            "/glmp.20261222/glmp.t1215z.subh.f0245.co.grib2",
        ),
        (
            LAMP("2026-12-22 12:30", product="ltg_prb"),
            "/lmp.20261222/lmp.t1230z.1h_ltg_prb.2p5km.grib2",
        ),
        (
            DAFS(RUN, step=3, product="ifi", domain="alaska"),
            "/dafs.20261222/dafs.t12z.ifi.3km.ak.f003.grib2",
        ),
        (
            SPCPost(RUN),
            "/spc_post.20261222/grefs/spc_post.t12z.grefs_12.4hr.f004.grib2",
        ),
        (
            SPCPost(RUN, product="gefsmlp_tor_std"),
            "/gefs_mlp/spc_post.t12z.gefsmlp_tor_std.f048.grib2",
        ),
        (
            NLDAS("2026-12-20 17:00", product="vic.STRM"),
            "/nldas.20261220/vic.t12z.STRM.grbf17",
        ),
        (
            NLDAS("2026-12-20 17:00", product="force-a"),
            "/nldas.20261220/nldas.t12z.force-a.grb2f17",
        ),
        (UVI(RUN), "/uvi.20261222/uv.t12z.grbf01.grib2"),
        (StageIV(RUN), "/pcpanl.20261222/st4_conus.2026122212.01h.grb2"),
        (
            StageIV(RUN, product="24h", domain="alaska"),
            "/pcpanl.20261222/st4_ak.2026122212.24h.grb2",
        ),
        (CCPA(RUN), "/ccpa.20261222/12/ccpa.t12z.06h.hrap.conus.gb2"),
        (
            CCPA("2026-12-22 21:00", product="03h", grid="ndgd2p5"),
            "/ccpa.20261223/00/ccpa.t21z.03h.ndgd2p5.conus.gb2",
        ),
        (NSST("2026-12-22"), "/nsst.20261222/rtgssthr_grb_0.083.grib2"),
        (
            SeaIce("2026-12-22"),
            "/seaice_analysis.20261222/seaice.t00z.5min.grb.grib2",
        ),
        (
            SeaIce("2026-12-22", product="30min"),
            "/seaice_analysis.20261222/seaice.t00z.grb.grib2",
        ),
        (
            SeaIce("2026-12-22", product="south12"),
            "/seaice_analysis.20261222/seaice.t00z.south12psg.grib2",
        ),
        (
            SeaIce("2026-12-22", product="engice"),
            "/seaice_analysis.20261222/engice.t00z.grb.grib2",
        ),
        (CIP(RUN), "/cip.20261222/cip.t12z.3km.grib2"),
        (
            GTGN("2026-12-22 12:15"),
            "/gtgn.20261222/12/gtgn.t1215z.3km.grib2",
        ),
        (
            MRMS(RUN, product="MultiSensor_QPE_24H_Pass2", domain="hawaii"),
            (
                "/HAWAII/MultiSensor_QPE_24H_Pass2_00.00/20261222/"
                "MRMS_MultiSensor_QPE_24H_Pass2_00.00_20261222-120000.grib2.gz"
            ),
        ),
        (
            UVI(RUN, product="uv.noontime"),
            "/uvi.20261222/uv.noontime.t12z.d1.grib2",
        ),
        (GLWU(RUN), "/glwu.20261222/glwu.grlc_2p5km.t12z.grib2"),
        (
            NWPS(RUN, office="box"),
            "/er.20261222/box/12/CG1/nwps.t12z.cg1.box.grib2",
        ),
        (
            FENSWave(RUN, step=6),
            "/fens_wave.20261222/12/ENSEMBLE.halfDegree.OCN.fcst_et000.006.2026122212",
        ),
        (
            RTOFS("2026-12-22", region="guam"),
            "/rtofs.20261222/rtofs_glo.t00z.f024_guam_std.grb2",
        ),
        (
            RTOFS("2026-12-22", product="nowcast"),
            "/rtofs.20261222/rtofs_glo.t00z.n024_west_atl_std.grb2",
        ),
        (
            STOFS2D(RUN, step=2),
            "/stofs_2d_glo.20261222/stofs_2d_glo.t12z.conus.east.f002.grib2",
        ),
        (
            STOFS2D("2021-06-15 12:00"),
            "/estofs.20210615/estofs.t12z.conus.east.f000.grib2",
        ),
        (
            STOFS3D(RUN, step=2, region="guam"),
            "/stofs_3d_pac.20261222/stofs_3d_pac.t12z.guam.f002.grib2",
        ),
        (
            ETSS(RUN, product="tide", grid="conus_625m"),
            "/etss.20261222/etss.t12z.tide.con625m.grib2",
        ),
        (
            PETSS(RUN, statistic="e90", grid="alaska"),
            "/petss.20261222/petss.t12z.stormtide_e90_1hr_inc_dat.ala3km.grib2",
        ),
    ],
    ids=lambda value: getattr(value, "MODEL_NAME", ""),
)
def test_names_seen_on_the_servers(model, name):
    """One example of each layout, copied from a listing."""
    assert next(iter(model.SOURCES.values())).url.endswith(name)


@pytest.mark.parametrize(
    ("model", "file", "variable", "level"),
    [
        (HRDPS, "HRDPS_TMP_ISBL_0500_RLatLon0.0225", "TMP", "ISBL_0500"),
        (HRDPS, "HRDPS_APCP-Accum12h_Sfc_RLatLon0.0225", "APCP-Accum12h", "Sfc"),
        (RDPS, "RDPS_Precip-Accum6h_Sfc_RLatLon0.09", "Precip-Accum6h", "Sfc"),
        (GDPS, "GDPS_AirTemp-Max_AGL-2m_LatLon0.15", "AirTemp-Max", "AGL-2m"),
        (GDPS, "GDPS_Pressure_PVU-1.5_LatLon0.15", "Pressure", "PVU-1.5"),
    ],
)
def test_canadian_file_names_are_taken_apart(model, file, variable, level):
    """The variable and the level are read from the name of the file."""
    source = model(RUN, step=6).SOURCES["msc"]
    name = f"20261222T12Z_MSC_{file}_PT006H.grib2"
    found = re.fullmatch(source.file_pattern, name)
    assert (found["variable"], found["level"]) == (variable, level)
    assert source.parse_metadata(name)["resolution"] in file


def test_storms_can_be_given_by_their_atcf_id():
    """``al052023`` is the storm that the files call ``05l``."""
    for given, name in (("al052023", "05l"), ("EP142026", "14e"), ("14E", "14e")):
        url = HAFSB("2026-09-15", storm=given).SOURCES["aws"].url
        assert f"/00/{name}.2026091500." in url


@pytest.mark.parametrize("storm", ["../../../evil", "14", "14e/../x", "14é"])
def test_a_storm_that_cannot_be_one(storm):
    """It becomes a part of the address, and of the name of the local file."""
    with pytest.raises(ValueError, match="is not a storm"):
        _ = HAFSA(RUN, storm=storm).SOURCES


def test_rrfs_ensemble_products():
    """A member and the products that only members have imply each other."""
    first = RRFS(RUN, product="2dfldnomads")
    assert first.params["member"] == 1
    third = RRFS(RUN, member=3)
    assert third.params["product"] == "prslevnomads"
    assert "/m003/rrfs.t12z.m003.prslevnomads.3km." in third.SOURCES["aws"].url
    for options in ({"product": "subh"}, {"domain": "na"}):
        with pytest.raises(ValueError, match="RRFS ensemble has no"):
            RRFS(RUN, member=1, **options)


def test_the_first_step_is_used_if_none_is_given():
    """Not every file starts at step 0."""
    assert RRFS(RUN, product="subh").step == 1
    assert NBM(RUN, product="global").step == 6
    assert AIFS(RUN, product="waef-ep").step == 240
    assert GFS(RUN).step == 0


def test_cfs_ocean_files():
    """The finer ocean data only exist as monthly means."""
    with pytest.raises(ValueError, match="ocnf"):
        CFS(RUN, kind="ocnh")
    url = CFS(RUN, kind="ocnh", product="monthly_means").SOURCES["aws"].url
    assert url.endswith("monthly_grib_01/ocnh.01.2026122212.202612.avrg.grib.grb2")


def test_files_without_an_index_say_what_to_do(tmp_path):
    """The notebook view does not promise an index that is not there."""
    model = NAVGEM(RUN, save_dir=tmp_path)
    assert "No index is published" in model._repr_html_()
    assert "H.contents()" in model._repr_html_()


def test_reforecast_files_can_be_saved_and_indexed(tmp_path):
    """Windows allows no colon in a name, and the wave index replaces ``.grib2``."""
    model = GEFSReforecast("2017-08-22", save_dir=tmp_path)
    assert "Days:1-10" in model.SOURCES["aws"].url
    assert ":" not in str(model.local_path.relative_to(tmp_path))
    source = GEFSWaveReforecast("2010-01-05 03:00").SOURCES["aws"]
    assert source.index_urls == [source.url.replace(".grib2", ".idx")]


@pytest.mark.parametrize(
    ("model", "options", "reason"),
    [
        (NAEFS, {"product": "an", "grid": "conus"}, "regional grids"),
        (NAEFS, {"product": "dv"}, "only exists for grid='conus'"),
        (CDAS, {"product": "sfluxgrb", "grid": "h"}, "has no grid='h'"),
        (URMA, {"product": "snow_06h", "domain": "alaska"}, "only for domain='conus'"),
        (SPCPost, {"product": "gefsct", "lag": 6}, "has no lag"),
        (GEFS_BC, {"product": "qpf_anv", "grid": "conus"}, "no grid='conus'"),
        (GEFS_BC, {"grid": "alaska"}, "only has statistics"),
        (GEFS_BC, {"product": "an", "member": "spr"}, "no member='spr'"),
        (GEFS_BC, {"product": "qpf_06h", "grid": "alaska"}, "no grid='alaska'"),
        (CMCE, {"product": "bc", "member": "avg"}, "only 0–20"),
        (CORe, {"member": 4}, "product='spgb'"),
        (RTMA, {"product": "pcp", "domain": "guam"}, "only for domain='conus'"),
        (AQM, {"domain": "hawaii", "bias_corrected": True}, "only available for"),
        (LAMP, {"domain": "alaska", "product": "ltg_prb"}, "not available for"),
        (LAMP, {"minute": 15}, "only for product='subh'"),
        (ICON, {"variable": "T"}, "such as level=850 for 850 hPa"),
        (ICON, {"variable": "T_2M", "level": 2}, "not known to have levels"),
        (ICON, {"variable": "T", "level": "850 hPa"}, "not a number"),
        (ICON, {"product": "d2", "member": 21}, "members 1 to 20"),
        (ICON, {"minute": 15}, "not possible for 'global'"),
        (ICON, {"product": "d2", "minute": 5}, "every 15 minutes"),
        (ICON, {"variable": "HSURF", "step": 6}, "without lead times"),
        (AICON, {"variable": "T"}, "on several levels"),
        (AROME, {"resolution": "0p01", "product": "IP1"}, "needs resolution='0p025'"),
        (AROME, {"resolution": "0p01", "boundary": "ifs"}, "needs resolution"),
        (ARPEGE, {"resolution": "0p1", "product": "SP3"}, "resolution='0p25'"),
        (DAFS, {"domain": "alaska"}, "only has product='ifi'"),
        (ETSS, {"product": "tide"}, "no grid='conus'"),
        (NWPS, {}, "requires the forecast office"),
    ],
)
def test_combinations_that_do_not_exist(model, options, reason):
    """They are refused at once, with what does exist."""
    with pytest.raises(ValueError, match=reason):
        model(RUN, **options)


@pytest.mark.parametrize(
    ("H", "reason"),
    [
        (StageIV(RUN, domain="ak"), "'06h' and '24h'"),
        (StageIV("2026-12-22 13:00", product="24h"), "12"),
        (CCPA("2026-12-22 13:00"), "00, 06, 12"),
        (MRMS(RUN, product="MergedRhoHV", domain="guam"), "continental US"),
        (MRMS(RUN, product="RotationTrack60min", domain="alaska"), "not made for Al"),
    ],
)
def test_why_an_observation_is_missing(H, reason):
    """The options and times that do not go together are explained."""
    assert reason in " ".join(H._reasons())


def test_no_reason_is_given_for_what_exists():
    """All composites are made for every region."""
    for product in ("MergedReflectivityComposite", "LayerCompositeReflectivity_Low"):
        assert not MRMS(RUN, product=product, domain="alaska")._reasons()


def test_reforecasts_go_further_on_wednesdays():
    """A missing file is explained by the day of the week."""
    tuesday = GEFSReforecast("2017-08-22", days="10-35", member=7)
    assert len(tuesday._reasons()) == 2
    assert not GEFSReforecast("2017-08-23", days="10-35", member=7)._reasons()


def test_minutes_of_a_lead_time_count_for_the_valid_time():
    """LAMP has files for every 15 minutes of the first hours."""
    H = LAMP("2026-12-22 12:15", step=2, product="subh", minute=45)
    assert f"{H.valid_date:%H:%M}" == "15:00"


DWD = "https://opendata.dwd.de/weather/nwp/v1/m"


@pytest.mark.parametrize(
    ("options", "path"),
    [
        ({}, "icon/p/T_2M/r/2026-12-22T12:00/s/PT006H00M.grib2"),
        (
            {"product": "eu", "variable": "t", "level": 850},
            "icon-eu/p/T/lvt1/100/lv1/85000/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
        (
            {"product": "d2", "variable": "T", "level": 65, "level_type": "model"},
            "icon-d2/p/T/lvt1/150/lv1/65/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
        (
            {"product": "d2", "variable": "T_SO", "level": 0},
            "icon-d2/p/T_SO/lvt1/106/lv1/0.0/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
        (
            {"product": "d2", "variable": "T_SO", "level": "0.005"},
            "icon-d2/p/T_SO/lvt1/106/lv1/0.005/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
        (
            {"product": "d2-ruc", "variable": "TOT_PREC", "minute": 5},
            "icon-d2-ruc/p/TOT_PREC/r/2026-12-22T12:00/s/PT006H05M.grib2",
        ),
        (
            {"product": "d2-ruc", "variable": "SRH", "level": 3000},
            "icon-d2-ruc/p/SRH/lvt1/103/lv1/3000/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
        (
            {"member": 3},
            "icon-eps/p/T_2M/r/2026-12-22T12:00/e/03/s/PT006H00M.grib2",
        ),
        (
            {"product": "art", "variable": "T", "level": 120},
            "icon-art/p/T/lvt1/150/lv1/120/r/2026-12-22T12:00/s/PT006H00M.grib2",
        ),
    ],
)
def test_each_field_of_icon_has_its_own_address(options, path):
    """The address has the variable, the level, the run, the member and the step."""
    H = ICON(RUN, step=6, **options)
    assert H.SOURCES["dwd"].url == f"{DWD}/{path}"
    # Windows allows no colon in a file name.
    assert ":" not in H.local_path.relative_to(H.save_dir).as_posix()


def test_aicon_is_on_model_levels():
    """It has the same layout as ICON, but no pressure levels."""
    url = AICON(RUN, step=6, variable="T", level=13).SOURCES["dwd"].url
    assert url == (
        f"{DWD}/aicon/p/T/lvt1/150/lv1/13/r/2026-12-22T12:00/s/PT006H00M.grib2"
    )


@pytest.mark.parametrize(
    ("hour", "options", "steps"),
    [
        (0, {}, "0–78, 81–180 every 3"),
        (6, {}, "0–78, 81–120 every 3"),
        (0, {"member": 1}, "0–75, 78–180 every 3"),
        (6, {"member": 1}, "0–120 every 6"),
        (0, {"product": "eu"}, "0–78, 81–120 every 3"),
        (3, {"product": "eu"}, "0–51"),
        (0, {"product": "eu", "variable": "U_10M"}, "0–120"),
        (6, {"product": "eu", "member": 1}, "0–75, 78–120 every 3"),
        (3, {"product": "d2"}, "0–48"),
        (1, {"product": "d2-ruc"}, "0–27"),
        (0, {"product": "art-eu"}, "0–51, 54–120 every 3"),
        (0, {"variable": "CLAT"}, "0"),
    ],
)
def test_lead_times_of_icon(hour, options, steps):
    """They depend on the run, the product, the ensemble and the variable."""
    H = ICON(f"2026-12-22 {hour:02d}:00", **options)
    assert spans(H.steps) == steps
    assert hour in H.cycles


def test_minutes_of_icon_count_for_the_valid_time():
    """Germany has precipitation every 15 minutes."""
    H = ICON(RUN, step=2, product="d2", variable="TOT_PREC", minute=45)
    assert f"{H.valid_date:%H:%M}" == "14:45"


@pytest.mark.parametrize(
    ("H", "path"),
    [
        (AROME(RUN), "arome/0025/SP1/arome__0025__SP1__00H06H"),
        (AROME(RUN, step=6), "arome/0025/SP1/arome__0025__SP1__00H06H"),
        (AROME(RUN, step=7), "arome/0025/SP1/arome__0025__SP1__07H12H"),
        (AROME(RUN, step=51), "arome/0025/SP1/arome__0025__SP1__49H51H"),
        (
            AROME(RUN, step=7, resolution="0p01", product="HP1"),
            "arome/001/HP1/arome__001__HP1__07H",
        ),
        (
            AROME(RUN, step=24, boundary="ifs", product="IP5"),
            "aromeifs/0025/IP5/aromeifs__0025__IP5__19H24H",
        ),
        (
            AROME_OM(RUN, step=6, domain="nouvelle-caledonie"),
            "arome-om/NCALED/0025/SP1/arome-om-NCALED__0025__SP1__006H",
        ),
        (ARPEGE(RUN, step=24), "arpege/025/SP1/arpege__025__SP1__000H024H"),
        (ARPEGE(RUN, step=73), "arpege/025/SP1/arpege__025__SP1__073H102H"),
        (
            ARPEGE(RUN, step=102, resolution="0p1", product="IP1"),
            "arpege/01/IP1/arpege__01__IP1__097H102H",
        ),
        (
            MFWAM(RUN),
            "vague-surcote/MFWAM/01/SP1/vague-surcote-MFWAM__01__SP1__001H",
        ),
        (
            MFWAM(RUN, step=51, domain="france"),
            "vague-surcote/MFWAM/0025/SP1/vague-surcote-MFWAM__0025__SP1__051H",
        ),
    ],
)
def test_files_of_meteo_france(H, path):
    """The step chooses the file that has this hour in it."""
    run = "2026-12-22T12:00:00Z"
    assert H.SOURCES["meteofrance"].url.endswith(f"/pnt/{run}/{path}__{run}.grib2")


def test_overseas_reflectivity_begins_at_the_first_hour():
    """Two packages of ``AROME_OM`` have no file for step 0."""
    assert AROME_OM(RUN).step == 0
    for product in ("HP3", "IP4"):
        H = AROME_OM(RUN, product=product)
        assert H.step == 1
        assert f"__{product}__001H__" in H.SOURCES["meteofrance"].url


def test_a_file_that_meteo_france_does_not_have_is_explained():
    """A step after the last file is not looked for in another one."""
    H = AROME(RUN, step=60)
    assert "52H60H" in H.SOURCES["meteofrance"].url
    assert "steps 0–51, not 60" in " ".join(H._reasons())


def test_hafs_waves_are_not_forecast_in_every_basin():
    """A missing wave file is explained by the basin of the storm."""
    assert "Atlantic" in HAFSA(RUN, storm="08p", product="ww3")._reasons()[-1]
    assert "Atlantic" not in str(HAFSA(RUN, storm="14e", product="ww3")._reasons())


def test_offered_storms_are_those_with_files(monkeypatch):
    """``HWRF`` takes the number or name of a storm of that run."""
    monkeypatch.setattr(HWRF, "storms", classmethod(lambda cls, date: ["zita08p"]))
    for storm in ("08p", "Zita", "ZITA08P"):
        assert "/zita08p." in HWRF(RUN, storm=storm).SOURCES["nomads"].url
    with pytest.raises(ValueError, match="Available: zita08p"):
        _ = HWRF(RUN, storm="09p").SOURCES


def test_names_of_active_hurricanes(monkeypatch):
    """HAFS has files for each storm by number; NOMADS tells their names."""
    pages = {
        "/hafs/prod/inphfsa/": '<a href="message1">message1</a> message2',
        "/hafs/prod/inphfsa/message1": "NHC 14E KENNETH 20261222 1200 170N 1180W",
        "/hafs/prod/inphfsa/message2": "NHC",
    }
    monkeypatch.setattr(
        hurricane._http, "get_text", lambda url: pages[url.removeprefix(NOMADS)]
    )
    monkeypatch.setattr(hurricane, "_STORMS", hurricane._StormLookup())
    assert "/14e." in HAFSA(RUN, storm="Kenneth").SOURCES["aws"].url
    with pytest.raises(ValueError, match="kenneth"):
        HAFSA(RUN, storm="Zita")


def test_storms_are_listed_from_the_first_server_that_has_the_run(monkeypatch):
    """A server that is down is only a problem if no other one knows."""
    asked = []

    def answer(url):
        asked.append(url)
        if "amazonaws" in url:
            raise SourceUnavailableError("down")
        if "2026122212" in url.replace("/", ""):
            return '<a href="14e.2026122212.hfsa.x">14e.2026122212.hfsa.x</a>'
        raise DataNotFoundError("missing")

    monkeypatch.setattr(hurricane._http, "get_text", answer)
    assert HAFSA.storms(RUN) == ["14e"]
    assert len(asked) == 2
    with pytest.raises(SourceUnavailableError):
        HAFSA.storms("2026-12-21")
    assert HWRF.storms("2026-12-21") == []


def test_storms_of_the_old_hurricane_model(monkeypatch):
    """HWRF has the name in its files as well."""
    page = '"zita08p.2026122212.hwrfprs.core.0p015.f000.grb2" "x.txt"'
    monkeypatch.setattr(hurricane._http, "get_text", lambda url: page)
    assert HWRF.storms(RUN) == ["zita08p"]


def test_storms_of_hmon(monkeypatch):
    """HMON is asked for its own storms, and says its own name."""
    asked = []
    page = '"invest95l.2026122212.hmonprs.d1.0p20.f000.grb2"'
    monkeypatch.setattr(
        hurricane._http, "get_text", lambda url: asked.append(url) or page
    )
    assert HMON.storms(RUN) == ["invest95l"]
    assert asked == [f"{NOMADS}/hmon/prod/hmon.20261222/12/"]
    assert "/invest95l." in HMON(RUN, storm="95l").SOURCES["nomads"].url
    with pytest.raises(ValueError, match="HMON has no storm '09p'"):
        _ = HMON(RUN, storm="09p").SOURCES


def test_met_office_files_start_with_the_time_they_are_for():
    """The quarter hours of UKV have their own files."""
    bucket = "https://met-office-atmospheric-model-data.s3.amazonaws.com"
    assert UKMOGlobal("2026-12-28", step=6).SOURCES["aws"].url == (
        f"{bucket}/global-deterministic-10km/20261228T0000Z/20261228T0600Z-PT0006H00M-"
    )
    assert UKV("2026-12-28 03:00", step=30, minute=15).SOURCES["aws"].url == (
        f"{bucket}/uk-deterministic-2km/20261228T0300Z/20261229T0915Z-PT0030H15M-"
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("wind_gust_at_10m_max-PT03H", ("10 m above ground", "max over 3 h")),
        ("precipitation_accumulation-PT01H", ("surface", "accumulated over 1 h")),
        ("temperature_on_pressure_levels", ("pressure levels", None)),
        ("temperature_at_screen_level", ("screen level", None)),
    ],
)
def test_met_office_names_tell_level_and_statistic(name, expected):
    """They become columns of the inventory."""
    source = UKMOGlobal("2026-12-28", step=6).SOURCES["aws"]
    row = source.read_name(f"x/20261228T0600Z-PT0006H00M-{name}.nc")
    assert (row["level"], row["statistic"]) == expected


def test_met_office_lead_times_depend_on_the_run():
    """Only some runs are long."""
    assert UKV("2026-12-28 03:00").steps[-1] == 120
    assert UKV("2026-12-28 06:00").steps[-1] == 54
    assert UKV("2026-12-28 04:00").steps[-1] == 12
    assert UKV("2026-12-28 04:00", minute=45).steps[-1] == 11
    assert UKMOGlobal("2026-12-28 06:00").steps[-1] == 69
    assert UKMOGlobal("2026-12-28 12:00").steps[-3:] == [156, 162, 168]


@pytest.mark.parametrize(
    ("date", "product", "name"),
    [
        ("2025-01-05 04:00", "sfc", "an.sfc.128_167_2t.ll025sc.2025010100_2025013123"),
        ("2025-01-01 23:00", "pl", "an.pl.128_131_u.ll025uv.2025010100_2025010123"),
        (
            "2025-01-16 06:00",
            "accumu",
            "fc.sfc.accumu.128_142_lsp.ll025sc.2025011606_2025020106",
        ),
        (
            "2025-06-01",
            "invariant",
            "invariant.128_172_lsm.ll025sc.1979010100_1979010100",
        ),
    ],
)
def test_era5_files_are_chosen_by_the_times_in_their_names(date, product, name):
    """Accumulations: the end of one file is the start of the next."""
    source = ERA5(date, product=product).SOURCES["aws"]
    assert source.url.startswith("https://nsf-ncar-era5.s3.amazonaws.com/e5.oper.")
    assert source.read_name(f"e5.oper.{name}.nc") is not None


def test_era5_accumulations_that_start_later_are_in_the_next_file():
    """The run at 06 on the 16th is not in the first half of the month."""
    source = ERA5("2025-01-16 06:00", product="accumu").SOURCES["aws"]
    first = "e5.oper.fc.sfc.accumu.128_142_lsp.ll025sc.2025010106_2025011606.nc"
    assert source.read_name(first) is None


# ── Same rules as in v1 ────────────────────────────────────────────────────


def test_hrrr_uses_original_archive_file_layout():
    """Construct the expected operational HRRR URL and forecast step."""
    model = HRRR(datetime(2024, 6, 15, 18), step=6, product="sfc")

    assert model.SOURCES["aws"].url == (
        "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
        "hrrr.20240615/conus/hrrr.t18z.wrfsfcf06.grib2"
    )


def test_refs_defaults_to_first_available_forecast_step():
    """Default REFS initialization to its first available lead time."""
    model = REFS(datetime(2026, 9, 1))

    assert model.step == 1
    assert ".f01.conus.grib2" in model.SOURCES["aws"].url
    assert model.SOURCES["aws"].url.startswith(
        "https://noaa-rrfs-ops-pds.s3.amazonaws.com/"
    )


def test_refs_explicit_zero_step_uses_legacy_fallback():
    """Map explicit REFS f000 requests to f001 with a warning."""
    with pytest.warns(UserWarning, match="REFS does not include step=0"):
        model = REFS(datetime(2026, 9, 1), step=0)

    assert model.step == 1


def test_refs_rejects_ffri_outside_conus():
    """Reject the CONUS-only flash-flood product on other domains."""
    with pytest.raises(ValueError, match="only available for domain='conus'"):
        REFS(datetime(2026, 9, 1), product="ffri", domain="ak")


@pytest.mark.parametrize(
    ("model_class", "model_name"),
    [(GFS, "gfs"), (GDAS, "gdas")],
)
def test_gfs_family_uses_historical_url_layout(model_class, model_name):
    """Switch GFS and GDAS URL layouts at the v16.0 transition."""
    old = model_class(datetime(2021, 3, 22))
    new = model_class(datetime(2021, 3, 23))

    assert f"/{model_name}.20210322/00/atmos/" not in old.SOURCES["aws"].url
    assert f"/{model_name}.20210323/00/atmos/" in new.SOURCES["aws"].url


@pytest.mark.parametrize(
    ("product", "filename"),
    [("scda", "-oper-fc.grib2"), ("scwv", "-wave-fc.grib2")],
)
def test_ifs_maps_short_cutoff_products_after_stream_change(product, filename):
    """Map pre-50r1 stream names to their operational equivalents."""
    model = IFS(datetime(2026, 6, 1), product=product)

    assert f"/{product}/" not in model.SOURCES["aws"].url
    assert filename in model.SOURCES["aws"].url


# ── RRFS and REFS ──────────────────────────────────────────────────────────


def test_rrfs_deterministic_sources_use_operational_urls():
    """AWS and NOMADS use the same path for the operational run."""
    model = RRFS(datetime(2026, 9, 1, 0), step=12)

    expected_path = "rrfs.20260901/00/rrfs.t00z.prslev.3km.f012.conus.grib2"
    assert model.SOURCES["aws"].url == (
        f"https://noaa-rrfs-ops-pds.s3.amazonaws.com/{expected_path}"
    )
    assert model.SOURCES["nomads"].url == (
        f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/rrfs/prod/{expected_path}"
    )


def test_rrfs_subhourly_and_domain_aliases():
    """Sub-hourly files are 2.5 km for Puerto Rico, and names are flexible."""
    model = RRFS(
        datetime(2026, 9, 1, 6),
        step=3,
        product="subh",
        domain="puerto rico",
    )

    assert model.params["domain"] == "pr"
    assert model.SOURCES["aws"].url.endswith(
        "rrfs.20260901/06/rrfs.t06z.2dfld.2p5km.subh.f003.pr.grib2"
    )


def test_rrfs_ensemble_member_sources():
    """Ensemble members are in their own folder."""
    model = RRFS(
        datetime(2026, 9, 1, 12),
        step=6,
        product="2dfldnomads",
        member=1,
        domain="alaska",
    )

    expected_path = (
        "rrfsens.20260901/12/m001/rrfs.t12z.m001.2dfldnomads.3km.f006.ak.grib2"
    )
    assert model.SOURCES["aws"].url == (
        f"https://noaa-rrfs-ops-pds.s3.amazonaws.com/{expected_path}"
    )
    assert model.SOURCES["nomads"].url == (
        f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/rrfs/prod/{expected_path}"
    )


def test_rrfs_north_america_resolution():
    """The North America domain is 13 km."""
    model = RRFS(datetime(2026, 9, 1), domain="na")

    assert model.SOURCES["aws"].url.endswith(
        "rrfs.20260901/00/rrfs.t00z.prslev.13km.f000.na.grib2"
    )


@pytest.mark.parametrize("date", ["2026-08-20 12:00", "2026-12-20 12:00"])
@pytest.mark.parametrize(
    ("model", "path"),
    [
        (RRFS, "rrfs.{}/12/rrfs.t12z.prslev.3km.f006.conus.grib2"),
        (RRFSFireWx, "firewx.{}/12/rrfs.t12z.2dfld.1p5km.f006.firewx_lcc.grib2"),
        (REFS, "refs.{}/12/ensprod/refs.t12z.mean.f06.conus.grib2"),
    ],
)
def test_all_runs_are_in_the_same_bucket(model, path, date):
    """Also those from before the models became operational."""
    H = model(date, step=6)
    assert list(H.SOURCES) == ["aws", "nomads"]
    assert H.SOURCES["aws"].url == (
        "https://noaa-rrfs-ops-pds.s3.amazonaws.com/" + path.format(f"{H.date:%Y%m%d}")
    )
