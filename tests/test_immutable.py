import copy
import json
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


@pytest.mark.parametrize("value", [None, [], {1: "invalid"}, {"nested": {1: "invalid"}}])
def test_invalid_mapping_and_keys_are_rejected(value):
    with pytest.raises(TypeError):
        freeze_mapping(value)
