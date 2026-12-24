"""
Every model Herbie v2 knows.

This is the one list of models. ``from herbie.v2 import HRRR`` and
``Herbie.HRRR`` both come from here, and a test checks that no template is
missing.
"""

from herbie.v2.models.ai import AIGEFS, AIGFS, HGEFS, FourCastNetGFS, GraphCastGFS
from herbie.v2.models.canada import GDPS, HRDPS, RDPS
from herbie.v2.models.cfs import CFS
from herbie.v2.models.ecmwf import AIFS, IFS
from herbie.v2.models.galwem import GALWEM
from herbie.v2.models.gefs import GEFS, GEFSReforecast, GEFSWaveReforecast
from herbie.v2.models.gfs import GDAS, GFS, GDASWave, GFSWave
from herbie.v2.models.hiresw import HIRESW, HREF
from herbie.v2.models.hrrr import HRRR, HRRRAK
from herbie.v2.models.hurricane import HAFSA, HAFSB
from herbie.v2.models.naefs import CMCE, FENS, GEFS_BC, NAEFS
from herbie.v2.models.nam import NAM
from herbie.v2.models.navy import NAVGEM, NAVGEM_GODAE
from herbie.v2.models.nbm import NBM, NBMQMD
from herbie.v2.models.rap import RAP, RAPHistorical
from herbie.v2.models.reanalysis import CORe
from herbie.v2.models.rrfs import REFS, RRFS, RRFSFireWx
from herbie.v2.models.rtma import RTMA, RTMA_AK, RTMA_RU, URMA

__all__ = [
    "AIFS",
    "AIGEFS",
    "AIGFS",
    "CFS",
    "CMCE",
    "FENS",
    "GALWEM",
    "GDAS",
    "GDPS",
    "GEFS",
    "GEFS_BC",
    "GFS",
    "HAFSA",
    "HAFSB",
    "HGEFS",
    "HIRESW",
    "HRDPS",
    "HREF",
    "HRRR",
    "HRRRAK",
    "IFS",
    "NAEFS",
    "NAM",
    "NAVGEM",
    "NAVGEM_GODAE",
    "NBM",
    "NBMQMD",
    "RAP",
    "RDPS",
    "REFS",
    "RRFS",
    "RTMA",
    "RTMA_AK",
    "RTMA_RU",
    "URMA",
    "CORe",
    "FourCastNetGFS",
    "GDASWave",
    "GEFSReforecast",
    "GEFSWaveReforecast",
    "GFSWave",
    "GraphCastGFS",
    "RAPHistorical",
    "RRFSFireWx",
]
