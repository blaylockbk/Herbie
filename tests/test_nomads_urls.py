"""Tests for NOMADS model template URLs."""

from pathlib import Path


def test_model_templates_do_not_use_old_nomads_domain():
    """All model templates should use the cloud NOMADS hostname."""
    model_dir = Path(__file__).parents[1] / "src" / "herbie" / "models"
    old_domain = "nomads.ncep.noaa.gov"

    stale_templates = [
        path.name
        for path in model_dir.glob("*.py")
        if old_domain in path.read_text()
    ]

    assert not stale_templates, (
        f"Templates still use the old NOMADS domain: {stale_templates}"
    )
