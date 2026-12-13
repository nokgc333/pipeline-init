import copy
import pickle
from collections.abc import Mapping
from operator import delitem, setitem
from typing import Any, cast

import pytest


def test_mapping_interface() -> None:
    from pipeline_init.frozen import FrozenDict

    source = {"a": 1, "b": 2}
    frozen = FrozenDict(source)
    source["a"] = 9
    assert isinstance(frozen, Mapping)
    assert len(frozen) == 2
    assert list(frozen) == ["a", "b"]
    assert frozen["a"] == 1
    assert "a" in frozen and "missing" not in frozen
    assert frozen.get("a") == 1
    assert frozen.get("missing") is None
    assert frozen.get("missing", 3) == 3
    assert list(frozen.keys()) == ["a", "b"]
    assert list(frozen.items()) == [("a", 1), ("b", 2)]
    assert list(frozen.values()) == [1, 2]
    assert "FrozenDict" in repr(frozen)
    assert "'a': 1" in repr(frozen)
    with pytest.raises(KeyError):
        frozen["missing"]


@pytest.mark.parametrize(
    "method", ["__setitem__", "__delitem__", "clear", "update", "pop", "popitem", "setdefault"]
)
def test_no_mutating_attributes(method: str) -> None:
    from pipeline_init.frozen import FrozenDict

    frozen = FrozenDict({"a": 1})
    assert not hasattr(frozen, method)


def test_mapping_mutation_rejected() -> None:
    from pipeline_init.frozen import FrozenDict

    frozen = FrozenDict({"a": 1})
    with pytest.raises(TypeError):
        setitem(cast(Any, frozen), "a", 2)
    with pytest.raises(TypeError):
        delitem(cast(Any, frozen), "a")
    assert frozen == {"a": 1}


def test_mapping_equality_and_hash() -> None:
    from pipeline_init.frozen import FrozenDict

    frozen = FrozenDict({"a": 1, "b": (2, 3)})
    reordered = FrozenDict({"b": (2, 3), "a": 1})
    assert frozen == {"b": (2, 3), "a": 1}
    plain = {"a": 1, "b": (2, 3)}
    assert plain == frozen
    assert frozen == reordered
    assert frozen != {"a": 2}
    assert frozen != cast(object, [("a", 1), ("b", (2, 3))])
    assert hash(frozen) == hash(reordered)
    assert {frozen: "value"}[reordered] == "value"
    assert FrozenDict({}) == {}
    assert hash(FrozenDict({})) == hash(FrozenDict({}))


@pytest.mark.parametrize("value", [[], {}, ([],)])
def test_unhashable_values(value: object) -> None:
    from pipeline_init.frozen import FrozenDict

    with pytest.raises(TypeError):
        hash(FrozenDict({"a": value}))


@pytest.mark.parametrize("round_trip", ["pickle", "deepcopy"])
def test_round_trip(round_trip: str) -> None:
    from pipeline_init.frozen import FrozenDict, freeze

    frozen = freeze({"nested": [{"values": [1, 2]}]})
    restored = (
        pickle.loads(pickle.dumps(frozen)) if round_trip == "pickle" else copy.deepcopy(frozen)
    )
    assert isinstance(restored, FrozenDict)
    assert restored == frozen
    assert hash(restored) == hash(frozen)
    nested = restored["nested"]
    assert isinstance(nested, tuple)
    assert isinstance(nested[0], FrozenDict)
    assert nested[0]["values"] == (1, 2)
    with pytest.raises(TypeError):
        setitem(cast(Any, nested[0]), "values", ())


def test_freeze_nested_containers_and_isolation() -> None:
    from pipeline_init.frozen import FrozenDict, freeze

    values = [1, 2]
    table = {"values": values}
    source = {"tables": [table]}
    frozen = freeze(source)
    assert isinstance(frozen, FrozenDict)
    assert isinstance(frozen["tables"], tuple)
    assert isinstance(frozen["tables"][0], FrozenDict)
    assert frozen == {"tables": ({"values": (1, 2)},)}
    values.append(3)
    table["extra"] = []
    source.clear()
    assert frozen == {"tables": ({"values": (1, 2)},)}
    assert freeze([{"x": []}]) == ({"x": ()},)
    assert freeze({}) == {}
    assert freeze([]) == ()


def test_freeze_preserves_scalars_and_frozen_values() -> None:
    from pipeline_init.frozen import FrozenDict, freeze

    for value in (None, True, 1, 1.5, "text", b"data", (1, 2), FrozenDict({"a": 1})):
        assert freeze(value) is value
