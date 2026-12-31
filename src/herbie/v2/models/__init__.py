"""
Every model Herbie v2 knows.

This is the one list of models. ``from herbie.v2 import HRRR`` and
``Herbie.HRRR`` both come from here, and a test checks that no template is
missing.
"""

from herbie.v2.models.ai import (
    AIGEFS,
    AIGFS,
    HGEFS,
    FourCastNetGFS,
    GraphCastGFS,
    HRRRCast,
)
from herbie.v2.models.airquality import AQM, Dust, Smoke
from herbie.v2.models.analyses import CCPA, NSST, SeaIce, StageIV
from herbie.v2.models.aviation import CIP, DAFS, GTGN
from herbie.v2.models.canada import GDPS, HRDPS, RDPS
from herbie.v2.models.cfs import CDAS, CFS
from herbie.v2.models.dwd import AICON, ICON
from herbie.v2.models.ecmwf import AIFS, IFS
from herbie.v2.models.era5 import ERA5
from herbie.v2.models.galwem import GALWEM
from herbie.v2.models.gefs import GEFS, GEFSReforecast, GEFSWaveReforecast
from herbie.v2.models.gfs import GDAS, GFS, GDASWave, GFSWave
from herbie.v2.models.hiresw import HIRESW, HREF
from herbie.v2.models.hrrr import HRRR, HRRRAK
from herbie.v2.models.hurricane import HAFSA, HAFSB, HMON, HWRF
from herbie.v2.models.lamp import LAMP
from herbie.v2.models.land import NLDAS
from herbie.v2.models.meteofrance import AROME, AROME_OM, ARPEGE, MFWAM
from herbie.v2.models.mrms import MRMS
from herbie.v2.models.naefs import CMCE, FENS, GEFS_BC, NAEFS
from herbie.v2.models.nam import NAM
from herbie.v2.models.navy import NAVGEM, NAVGEM_GODAE
from herbie.v2.models.nbm import NBM, NBMQMD
from herbie.v2.models.ndfd import NDFD
from herbie.v2.models.ocean import RTOFS
from herbie.v2.models.rap import RAP, RAPHistorical
from herbie.v2.models.reanalysis import CORe
from herbie.v2.models.rrfs import REFS, RRFS, RRFSFireWx
from herbie.v2.models.rtma import RTMA, RTMA_AK, RTMA_RU, URMA
from herbie.v2.models.spc import SPCPost
from herbie.v2.models.surge import ETSS, PETSS, STOFS2D, STOFS3D
from herbie.v2.models.ukmo import UKV, UKMOGlobal
from herbie.v2.models.uvi import UVI
from herbie.v2.models.waves import GLWU, NWPS, FENSWave

__all__ = [
    "AICON",
    "AIFS",
    "AIGEFS",
    "AIGFS",
    "AQM",
    "AROME",
    "AROME_OM",
    "ARPEGE",
    "CCPA",
    "CDAS",
    "CFS",
    "CIP",
    "CMCE",
    "DAFS",
    "ERA5",
    "ETSS",
    "FENS",
    "GALWEM",
    "GDAS",
    "GDPS",
    "GEFS",
    "GEFS_BC",
    "GFS",
    "GLWU",
    "GTGN",
    "HAFSA",
    "HAFSB",
    "HGEFS",
    "HIRESW",
    "HMON",
    "HRDPS",
    "HREF",
    "HRRR",
    "HRRRAK",
    "HWRF",
    "ICON",
    "IFS",
    "LAMP",
    "MFWAM",
    "MRMS",
    "NAEFS",
    "NAM",
    "NAVGEM",
    "NAVGEM_GODAE",
    "NBM",
    "NBMQMD",
    "NDFD",
    "NLDAS",
    "NSST",
    "NWPS",
    "PETSS",
    "RAP",
    "RDPS",
    "REFS",
    "RRFS",
    "RTMA",
    "RTMA_AK",
    "RTMA_RU",
    "RTOFS",
    "STOFS2D",
    "STOFS3D",
    "UKV",
    "URMA",
    "UVI",
    "CORe",
    "Dust",
    "FENSWave",
    "FourCastNetGFS",
    "GDASWave",
    "GEFSReforecast",
    "GEFSWaveReforecast",
    "GFSWave",
    "GraphCastGFS",
    "HRRRCast",
    "RAPHistorical",
    "RRFSFireWx",
    "SPCPost",
    "SeaIce",
    "Smoke",
    "StageIV",
    "UKMOGlobal",
]
