"""Provide read-only mappings and recursive freezing for configuration values."""

from collections.abc import Iterator, Mapping
from typing import TypeVar

K = TypeVar("K")
V = TypeVar("V")


class FrozenDict(Mapping[K, V]):
    """Store a private mapping copy with hashes available when its values are hashable."""

    __slots__ = ("__data",)

    def __init__(self, data: Mapping[K, V]) -> None:
        self.__data = dict(data)

    def __getitem__(self, key: K) -> V:
        return self.__data[key]

    def __iter__(self) -> Iterator[K]:
        return iter(self.__data)

    def __len__(self) -> int:
        return len(self.__data)

    def __repr__(self) -> str:
        return f"FrozenDict({self.__data!r})"

    def __hash__(self) -> int:
        return hash(frozenset(self.__data.items()))


def freeze(value: object) -> object:
    """Copy dictionaries and lists recursively into read-only mappings and tuples."""
    if isinstance(value, dict):
        return FrozenDict({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value
