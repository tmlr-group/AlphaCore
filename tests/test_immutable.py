import copy
import json
import pickle
from dataclasses import asdict, dataclass

import pytest

from alphacore.immutable import FrozenMapping, freeze_mapping


def test_freeze_detaches_nested_mapping_and_sequence_inputs():
    source = {"steps": [{"name": "first"}], "tags": {"a", "b"}}
    frozen = freeze_mapping(source)
    source["steps"][0]["name"] = "changed"
    source["steps"].append({"name": "second"})
    assert frozen["steps"] == (FrozenMapping({"name": "first"}),)
    assert frozen["tags"] == frozenset({"a", "b"})
    with pytest.raises(TypeError):
        frozen["steps"][0]["name"] = "changed"
    with pytest.raises(TypeError):
        frozen["other"] = 1


def test_dataclass_and_json_wire_keep_existing_container_semantics():
    @dataclass
    class Record:
        values: object

    frozen = freeze_mapping({"steps": [{"name": "first", "cost": None}]})
    plain = asdict(Record(frozen))
    assert type(plain["values"]) is dict
    assert plain == {"values": {"steps": ({"name": "first", "cost": None},)}}
    assert json.loads(json.dumps(plain)) == {"values": {"steps": [{"name": "first", "cost": None}]}}
    plain["values"]["steps"][0]["name"] = "changed"
    assert frozen["steps"][0]["name"] == "first"
    assert copy.deepcopy(frozen) == {"steps": ({"name": "first", "cost": None},)}


@pytest.mark.parametrize("initial", [{}, {"value": 1}])
@pytest.mark.parametrize("target", ["root", "nested", "copy"])
def test_reinitialization_cannot_replace_frozen_contents(initial, target):
    frozen = freeze_mapping({"nested": initial} if target == "nested" else initial)
    if target == "nested":
        frozen = frozen["nested"]
    elif target == "copy":
        frozen = copy.copy(frozen)
    before = copy.deepcopy(frozen)

    with pytest.raises(TypeError, match="reinitialization"):
        frozen.__init__({"overwritten": True})

    assert copy.deepcopy(frozen) == before


@pytest.mark.parametrize("initial", [{}, {"value": 1}])
@pytest.mark.parametrize("delete", [False, True])
def test_backing_mapping_cannot_be_replaced_or_deleted(initial, delete):
    frozen = freeze_mapping(initial)

    with pytest.raises(TypeError, match="mutation"):
        if delete:
            del frozen._data
        else:
            frozen._data = {"overwritten": True}

    assert copy.deepcopy(frozen) == initial


@pytest.mark.parametrize("value", [None, [], {1: "invalid"}, {"nested": {1: "invalid"}}])
def test_invalid_mapping_and_keys_are_rejected(value):
    with pytest.raises(TypeError):
        freeze_mapping(value)


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_pickle_round_trip_preserves_nested_immutability(protocol):
    original = freeze_mapping({"steps": [{"name": "first"}], "tags": {"a", "b"}})

    restored = pickle.loads(pickle.dumps(original, protocol=protocol))

    assert isinstance(restored, FrozenMapping)
    assert isinstance(restored["steps"][0], FrozenMapping)
    assert restored == original
    assert restored is not original
    assert restored["steps"][0] is not original["steps"][0]
    with pytest.raises(TypeError, match="mutation"):
        restored._data = {}
    with pytest.raises(TypeError):
        restored["steps"][0]["name"] = "changed"


def test_cloudpickle_round_trip_preserves_frozen_slots():
    cloudpickle = pytest.importorskip("cloudpickle")
    original = freeze_mapping({"benchmark_config": {"problems": [{"answer": "17"}]}})

    restored = cloudpickle.loads(cloudpickle.dumps(original))

    assert restored == original
    assert isinstance(restored["benchmark_config"], FrozenMapping)
    with pytest.raises(TypeError, match="mutation"):
        restored["benchmark_config"]._data = {}
