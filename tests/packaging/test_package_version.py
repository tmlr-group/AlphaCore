"""The public runtime identity must agree with installed distribution metadata."""

from importlib.metadata import version

import alphacore


def test_public_version_matches_distribution_metadata():
    assert alphacore.__version__ == version("alphacore")
