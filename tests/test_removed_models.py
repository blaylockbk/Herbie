"""Templates that were removed from v1."""

import pytest

from herbie import Herbie


def test_navgem_godae_points_to_v2():
    """The old address no longer works; the message names the v2 class."""
    with pytest.raises(AttributeError, match="herbie.v2 import NAVGEM_GODAE"):
        Herbie("2023-02-13 12:00", model="navgem_godae", variable="TMP:2 m")


def test_an_unknown_model_is_still_an_attribute_error():
    """As before, but not with the message about NAVGEM."""
    with pytest.raises(AttributeError, match="has no attribute 'no_such_model'"):
        Herbie("2023-02-13 12:00", model="no_such_model")


def test_the_other_navy_models_are_still_there():
    """They shared a file with the removed one."""
    import herbie.models

    assert herbie.models.navgem_nomads
    assert herbie.models.nogaps_ncei
