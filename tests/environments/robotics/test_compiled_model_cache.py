import sys
from types import SimpleNamespace

import pytest

from alphacore.environments.robotics.compiled_model_cache import CompiledModelCache


@pytest.fixture
def native(monkeypatch):
    calls = []

    def load(path, *, assets):
        calls.append(assets[path])
        return SimpleNamespace(value=bytearray(assets[path]))

    module = SimpleNamespace(
        __version__="test",
        MjModel=SimpleNamespace(from_binary_path=load),
        mj_sizeModel=lambda model: len(model),
        mj_saveModel=lambda model, path, buffer: buffer.__setitem__(slice(None), list(model)),
    )
    monkeypatch.setitem(sys.modules, "mujoco", module)
    return calls


def test_each_hit_loads_an_independent_model_and_corruption_fails(tmp_path, native):
    cache = CompiledModelCache(tmp_path)
    lookup = cache.lookup("<mujoco/>")
    assert lookup.key and lookup.model is None
    cache.save(lookup.key, b"model")
    first, second = cache.lookup("<mujoco/>"), cache.lookup("<mujoco/>")
    first.model.value[0] = 0
    assert second.model.value == b"model"
    assert cache.stats["hits"] == 2
    file = next(tmp_path.glob("*.mjb"))
    data = file.read_bytes()
    file.write_bytes(data[:-1] + b"X")
    with pytest.raises(ValueError, match="integrity"):
        cache.lookup("<mujoco/>")


def test_asset_content_changes_invalidate_even_with_same_file_size(tmp_path, native):
    mesh = tmp_path / "mesh.stl"
    mesh.write_bytes(b"first")
    xml = f'<mujoco><asset><mesh name="m" file="{mesh}"/></asset></mujoco>'
    cache = CompiledModelCache(tmp_path / "cache")
    first = cache.lookup(xml)
    cache.save(first.key, b"model")
    mesh.write_bytes(b"other")
    second = cache.lookup(xml)
    assert first.key != second.key and second.model is None


@pytest.mark.parametrize(
    "xml",
    [
        '<mujoco><include file="other.xml"/></mujoco>',
        "<mujoco><extension/></mujoco>",
        '<mujoco><asset><mesh file="absent.stl"/></asset></mujoco>',
        '<mujoco><compiler strippath="true"/></mujoco>',
        '<mujoco><asset><texture type="cube" fileleft="left.png"/></asset></mujoco>',
    ],
)
def test_unsupported_inputs_fall_back_without_caching(tmp_path, native, xml):
    cache = CompiledModelCache(tmp_path)
    lookup = cache.lookup(xml)
    assert lookup.key is lookup.model is None
    cache.save(lookup.key, object())
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("tag", ["hfield", "skin"])
def test_uncertain_relative_asset_resolution_is_not_cached(tmp_path, native, monkeypatch, tag):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "asset.bin").write_bytes(b"payload")
    cache = CompiledModelCache(tmp_path / "cache")
    lookup = cache.lookup(f'<mujoco><asset><{tag} file="asset.bin"/></asset></mujoco>')
    assert lookup.key is lookup.model is None


def test_failed_publication_leaves_no_partial_cache(tmp_path, native, monkeypatch):
    cache = CompiledModelCache(tmp_path)
    key = cache.lookup("<mujoco/>").key
    import os

    def fail(*args):
        raise OSError("publication failed")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="publication failed"):
        cache.save(key, b"model")
    assert not list(tmp_path.iterdir())


def test_native_mujoco_roundtrip_retains_independent_state(tmp_path):
    mujoco = pytest.importorskip("mujoco")
    xml = (
        "<mujoco><worldbody><body><freejoint/>"
        '<geom type="sphere" size=".1"/></body></worldbody></mujoco>'
    )
    cache = CompiledModelCache(tmp_path)
    lookup = cache.lookup(xml)
    cache.save(lookup.key, mujoco.MjModel.from_xml_string(xml))
    first, second = cache.lookup(xml).model, cache.lookup(xml).model
    assert first is not second and first.nq == second.nq == 7
    first.body_pos[1, 0] = 3
    assert second.body_pos[1, 0] == 0
