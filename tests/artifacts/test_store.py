from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from alphacore.artifacts.schemas import ArtifactRef, ProvenanceRef
from alphacore.artifacts.store import ArtifactStore, InMemoryArtifactStore


def test_put_ref_get_round_trip_is_content_addressed(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    artifact = store.put(
        b"proof",
        type_="witness",
        created_by="verifier",
        provenance=ProvenanceRef(id="run-1"),
        contamination_flags=["b", "a", "a"],
    )
    digest = hashlib.sha256(b"proof").hexdigest()

    assert artifact.id == digest
    assert artifact.hash == digest
    assert artifact.contamination_flags == ["a", "b"]
    assert artifact.content_ref == f"{digest[:2]}/{digest}"
    assert (store.root / artifact.content_ref).is_file()
    ref = store.ref(artifact)
    assert ref.type == "witness"
    assert ref.created_by == "verifier"
    assert ref.provenance == ProvenanceRef(id="run-1")
    assert ref.contamination_flags == ["a", "b"]
    assert store.get(ref) == b"proof"


def test_put_is_write_once_and_get_detects_tampering(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    artifact = store.put(b"original", type_="output", created_by="tool")
    path = store.root / (artifact.content_ref or "")
    path.write_bytes(b"tampered")

    with pytest.raises(ValueError, match="refusing false-success put"):
        store.put(b"original", type_="output", created_by="tool")

    with pytest.raises(ValueError, match="hash mismatch"):
        store.get(store.ref(artifact))


def test_new_bytes_publication_does_not_reread_the_completed_blob(tmp_path, monkeypatch):
    store = ArtifactStore(tmp_path / "artifacts")
    open_file = Path.open

    def refuse_read(path, mode="r", *args, **kwargs):
        if path.is_relative_to(store.root) and "r" in mode:
            pytest.fail("new bytes publication must not reread its owned staged content")
        return open_file(path, mode, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Path, "open", refuse_read)
        artifact = store.put(b"private immutable bytes", type_="output", created_by="test")
    assert store.get(store.ref(artifact)) == b"private immutable bytes"


@pytest.mark.parametrize(
    "bad_hash",
    [None, "../escape", "deadbeef", "g" * 64, "A" * 64],
)
def test_get_rejects_missing_or_malformed_hashes(tmp_path: Path, bad_hash: str | None) -> None:
    store = ArtifactStore(tmp_path)
    with pytest.raises(ValueError):
        store.get(ArtifactRef(id=bad_hash or "missing", hash=bad_hash))


def test_get_ignores_untrusted_location_and_uses_digest_path(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "root")
    artifact = store.put(b"safe", type_="file", created_by="tool")
    real_ref = store.ref(artifact)
    untrusted = ArtifactRef(
        id=real_ref.id,
        hash=real_ref.hash,
        location="../../outside",
    )

    assert store.get(untrusted) == b"safe"


def test_reference_resolves_across_store_instances(tmp_path: Path) -> None:
    first = ArtifactStore(tmp_path)
    ref = first.ref(first.put(b"shared", type_="blob", created_by="one"))
    assert ArtifactStore(tmp_path).get(ref) == b"shared"


@pytest.mark.parametrize(
    "store_factory", [ArtifactStore, InMemoryArtifactStore], ids=["file", "memory"]
)
def test_put_rejects_non_bytes_and_empty_metadata(
    tmp_path: Path, store_factory: type[ArtifactStore]
) -> None:
    store = store_factory(tmp_path) if store_factory is ArtifactStore else store_factory()
    with pytest.raises(TypeError):
        store.put("text", type_="text", created_by="x")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store.put(b"x", type_="", created_by="x")
    with pytest.raises(ValueError):
        store.put(b"x", type_="text", created_by="")
    source = tmp_path / "source.txt"
    source.write_bytes(b"x")
    with pytest.raises(ValueError):
        store.put_file(source, type_="", created_by="x")
    with pytest.raises(ValueError):
        store.put_file(source, type_="text", created_by="")


def test_artifact_store_uses_owner_only_permissions_and_tightens_existing_blob(
    tmp_path: Path,
) -> None:
    root = tmp_path / "artifacts"
    store = ArtifactStore(root)
    artifact = store.put(b"private prompt", type_="text/plain", created_by="test")
    ref = store.ref(artifact)
    blob = root / artifact.content_ref

    assert root.stat().st_mode & 0o777 == 0o700
    assert blob.parent.stat().st_mode & 0o777 == 0o700
    assert blob.stat().st_mode & 0o777 == 0o600

    blob.chmod(0o644)
    assert store.get(ref) == b"private prompt"
    assert blob.stat().st_mode & 0o777 == 0o600


def test_put_file_streams_content_into_the_content_addressed_store(tmp_path: Path) -> None:
    source = tmp_path / "large-output.log"
    content = (b"0123456789abcdef" * (128 * 1024)) + b"\nend\n"
    source.write_bytes(content)
    store = ArtifactStore(tmp_path / "artifacts")

    artifact = store.put_file(
        source,
        type_="bash_stdout",
        created_by="bash",
    )
    ref = store.ref(artifact)

    assert store.get(ref) == content
    assert store.verify(ref) is None


def test_put_file_publishes_the_bytes_read_before_source_replacement(tmp_path, monkeypatch):
    source = tmp_path / "changing-output.log"
    original, replacement = b"original-output", b"replaced-output"
    source.write_bytes(original)
    store = ArtifactStore(tmp_path / "artifacts")
    open_file = Path.open
    source_opens = 0
    changed = False

    class SourceReader:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def read(self, size=-1):
            nonlocal changed
            content = self.handle.read(size)
            if not content and not changed:
                source.write_bytes(replacement)
                changed = True
            return content

    def open_source(path, mode="r", *args, **kwargs):
        nonlocal source_opens
        handle = open_file(path, mode, *args, **kwargs)
        if path == source and mode == "rb":
            source_opens += 1
            return SourceReader(handle)
        return handle

    monkeypatch.setattr(Path, "open", open_source)
    artifact = store.put_file(source, type_="output", created_by="tool")

    assert changed and source_opens == 1
    assert artifact.hash == hashlib.sha256(original).hexdigest()
    assert store.get(store.ref(artifact)) == original
    assert len(tuple(store.root.glob("*/*"))) == 1


def test_put_file_concurrent_publication_keeps_one_complete_blob(tmp_path, monkeypatch):
    import alphacore.artifacts.store as storage

    source = tmp_path / "output.log"
    content = b"shared-output" * 1024
    source.write_bytes(content)
    store = ArtifactStore(tmp_path / "artifacts")
    link = storage.os.link
    publishers = Barrier(4)

    def publish(*args, **kwargs):
        publishers.wait(timeout=5)
        return link(*args, **kwargs)

    monkeypatch.setattr(storage.os, "link", publish)
    with ThreadPoolExecutor(max_workers=4) as workers:
        artifacts = tuple(
            workers.map(
                lambda _: store.put_file(source, type_="output", created_by="tool"), range(4)
            )
        )

    assert len({artifact.id for artifact in artifacts}) == 1
    assert store.get(store.ref(artifacts[0])) == content
    assert len(tuple(store.root.iterdir())) == 1
    assert len(tuple(store.root.glob("*/*"))) == 1


def test_put_file_refuses_existing_corruption_without_replacing_it(tmp_path):
    source = tmp_path / "output.log"
    source.write_bytes(b"original")
    store = ArtifactStore(tmp_path / "artifacts")
    artifact = store.put(b"original", type_="output", created_by="tool")
    blob = store.root / artifact.content_ref
    blob.write_bytes(b"corrupted")

    with pytest.raises(ValueError, match="refusing false-success put_file"):
        store.put_file(source, type_="output", created_by="tool")

    assert blob.read_bytes() == b"corrupted"
    assert len(tuple(store.root.iterdir())) == 1
    assert len(tuple(store.root.glob("*/*"))) == 1


@pytest.mark.parametrize("method", ["put", "put_file"])
def test_put_file_failed_staging_leaves_no_published_artifact(tmp_path, monkeypatch, method):
    import alphacore.artifacts.store as storage

    source = tmp_path / "output.log"
    source.write_bytes(b"output")
    store = ArtifactStore(tmp_path / "artifacts")

    def fail_sync(_):
        raise OSError("injected staging failure")

    monkeypatch.setattr(storage.os, "fsync", fail_sync)
    with pytest.raises(OSError, match="injected staging failure"):
        getattr(store, method)(
            source if method == "put_file" else b"output", type_="output", created_by="tool"
        )

    assert not tuple(store.root.iterdir())


def test_verify_streams_and_detects_tampering_without_returning_content(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    artifact = store.put(b"predicted cells", type_="matrix", created_by="state")
    ref = store.ref(artifact)

    assert store.verify(ref) is None

    (store.root / (artifact.content_ref or "")).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="hash mismatch"):
        store.verify(ref)


# InMemoryArtifactStore --------------------------------------------------------
def test_in_memory_round_trip_is_content_addressed() -> None:
    store = InMemoryArtifactStore()
    artifact = store.put(
        b"proof",
        type_="witness",
        created_by="verifier",
        provenance=ProvenanceRef(id="run-1"),
        contamination_flags=["b", "a", "a"],
    )
    digest = hashlib.sha256(b"proof").hexdigest()

    assert artifact.id == digest
    assert artifact.content_ref == f"{digest[:2]}/{digest}"
    ref = store.ref(artifact)
    assert ref.type == "witness"
    assert ref.contamination_flags == ["a", "b"]
    assert store.get(ref) == b"proof"
    assert store.verify(ref) is None


def test_in_memory_store_is_an_artifact_store_for_type_checks() -> None:
    assert isinstance(InMemoryArtifactStore(), ArtifactStore)


def test_in_memory_put_is_idempotent_per_digest() -> None:
    store = InMemoryArtifactStore()
    first = store.put(b"payload", type_="observation", created_by="backend")
    second = store.put(b"payload", type_="observation", created_by="backend")

    assert first.id == second.id
    assert store.get(store.ref(first)) == b"payload"


def test_in_memory_get_rejects_missing_content_and_bad_refs() -> None:
    store = InMemoryArtifactStore()
    missing = store.put(b"gone", type_="log", created_by="tool")
    dropped = InMemoryArtifactStore()

    with pytest.raises(ValueError, match="artifact content is missing"):
        dropped.get(store.ref(missing))
    with pytest.raises(ValueError):
        store.get(ArtifactRef(id="nothex", hash="nothex"))


@pytest.mark.parametrize(
    "store_factory", [ArtifactStore, InMemoryArtifactStore], ids=["file", "memory"]
)
def test_stores_reject_well_formed_hash_that_mismatches_id(
    tmp_path: Path, store_factory: type[ArtifactStore]
) -> None:
    store = store_factory(tmp_path) if store_factory is ArtifactStore else store_factory()
    with pytest.raises(ValueError, match="id and hash must match"):
        store.get(ArtifactRef(id="a" * 64, hash="b" * 64))


def test_in_memory_verify_missing_content_fails_loudly() -> None:
    store = InMemoryArtifactStore()
    ref = store.ref(store.put(b"gone", type_="log", created_by="tool"))
    dropped = InMemoryArtifactStore()
    with pytest.raises(ValueError, match="artifact content is missing"):
        dropped.verify(ref)


def test_in_memory_put_file_reads_source_into_the_store(tmp_path: Path) -> None:
    source = tmp_path / "episode-summary.json"
    source.write_bytes(b'{"steps": 12}')
    store = InMemoryArtifactStore()

    ref = store.ref(store.put_file(source, type_="application/json", created_by="recorder"))

    assert store.get(ref) == b'{"steps": 12}'
    with pytest.raises(ValueError, match="must be a file"):
        store.put_file(tmp_path / "absent.bin", type_="blob", created_by="x")


def test_in_memory_store_has_no_root_and_names_the_mistake() -> None:
    with pytest.raises(AttributeError, match="no root; use a file-backed ArtifactStore"):
        InMemoryArtifactStore().root  # noqa: B018 - asserting the loud failure
