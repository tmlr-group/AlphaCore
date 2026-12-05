"""Socket fixtures cannot use macOS's long default pytest temporary paths."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


@pytest.fixture
def socket_dir():
    # A private directory keeps parallel workers isolated and cleanup scoped.
    with TemporaryDirectory(prefix="ac-sock-", dir="/tmp") as directory:
        yield Path(directory)
