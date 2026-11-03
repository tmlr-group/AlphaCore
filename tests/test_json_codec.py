import pytest

from alphacore.json_codec import canonical_json_bytes


def test_canonical_json_preserves_order_independence_and_unicode_wire_encoding():
    value = {"b": [1, None, True], "a": "中文"}
    assert canonical_json_bytes(value) == b'{"a":"\\u4e2d\\u6587","b":[1,null,true]}'
    assert canonical_json_bytes(value) == canonical_json_bytes({"a": "中文", "b": [1, None, True]})


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_values_are_not_canonical_json(value):
    with pytest.raises(ValueError):
        canonical_json_bytes({"nested": [value]})
