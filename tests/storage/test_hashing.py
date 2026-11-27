import hashlib
from pathlib import Path

import pytest

from alphacore.hashing import file_sha256


@pytest.mark.parametrize("content", [b"", b"abc", bytes(range(256)) * 8193])
def test_hashes_complete_content_across_chunk_boundaries(tmp_path, content):
    path = tmp_path / "artifact.bin"
    path.write_bytes(content)
    assert file_sha256(path) == hashlib.sha256(content).hexdigest()


def test_file_errors_and_symlink_semantics_are_preserved(tmp_path):
    with pytest.raises(FileNotFoundError):
        file_sha256(tmp_path / "missing")
    with pytest.raises(IsADirectoryError):
        file_sha256(tmp_path)
    target = tmp_path / "target"
    target.write_bytes(b"artifact")
    link = tmp_path / "link"
    link.symlink_to(target)
    assert file_sha256(link) == file_sha256(target)


def test_reads_are_bounded_and_reader_is_closed(monkeypatch, tmp_path):
    class Reader:
        closed = False
        remaining = 2

        def __enter__(self):
            return self

        def __exit__(self, *error):
            self.closed = True

        def read(self, size):
            assert size == 1024 * 1024
            self.remaining -= 1
            return b"abc" if self.remaining >= 0 else b""

    reader = Reader()
    monkeypatch.setattr(Path, "open", lambda path, mode: reader)
    assert file_sha256(tmp_path / "large") == hashlib.sha256(b"abcabc").hexdigest()
    assert reader.closed


def test_cancelled_hash_never_opens_or_publishes_partial_digest(monkeypatch, tmp_path):
    def reject():
        raise TimeoutError("Caller deadline")

    monkeypatch.setattr(Path, "open", lambda *args: pytest.fail("Opened a cancelled artifact"))
    with pytest.raises(TimeoutError, match="Caller deadline"):
        file_sha256(tmp_path / "artifact", check=reject)


@pytest.mark.parametrize("fail_after_read", [1, 2])
def test_check_after_read_propagates_and_closes_the_reader(monkeypatch, tmp_path, fail_after_read):
    class Reader:
        reads = 0
        closed = False

        def __enter__(self):
            return self

        def __exit__(self, *error):
            self.closed = True

        def read(self, size):
            self.reads += 1
            return b"content" if self.reads == 1 else b""

    reader = Reader()
    monkeypatch.setattr(Path, "open", lambda *args: reader)

    def check():
        if reader.reads == fail_after_read:
            raise TimeoutError("Caller deadline")

    with pytest.raises(TimeoutError, match="Caller deadline"):
        file_sha256(tmp_path / "artifact", check=check)
    assert reader.closed and reader.reads == fail_after_read


def test_allowed_hash_with_check_preserves_exact_digest(tmp_path):
    content = b"bounded" * 400000
    path = tmp_path / "artifact"
    path.write_bytes(content)
    observations = []
    assert (
        file_sha256(path, check=lambda: observations.append(True))
        == hashlib.sha256(content).hexdigest()
    )
    assert observations
