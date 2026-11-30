"""JSON values decoded against trusted Python model annotations.

The input never supplies modules or constructors. Dataclass tags only select
among types already present in the expected schema, including union members.
"""
import base64
from dataclasses import fields, is_dataclass
from enum import Enum
from functools import cache
import json
import math
from pathlib import Path
from types import UnionType
from typing import Literal, TypeAliasType, Union, cast, get_args, get_origin, get_type_hints


type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]


def encode(value: object) -> JsonValue:
    if isinstance(value, Enum):
        return encode(value.value)
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError('Save contains a nonfinite number')
        return value
    if isinstance(value, (bytes, memoryview)):
        return base64.b64encode(value).decode('ascii')
    if isinstance(value, Path):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {'type': type(value).__name__, 'fields': {
            item.name: encode(getattr(value, item.name)) for item in fields(value) if item.init}}
    if isinstance(value, dict):
        return [[encode(key), encode(item)] for key, item in value.items()]
    if isinstance(value, (list, tuple)):
        return [encode(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((encode(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True))
    raise ValueError(f'Unsupported save value: {type(value).__name__}')


@cache
def _hints(model: type[object]) -> dict[str, object]:
    from .world import WorldMap
    return cast(dict[str, object], get_type_hints(model, localns={'WorldMap': WorldMap}))


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError('Expected a save array')
    return cast(list[object], value)


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError('Expected a save object')
    return cast(dict[str, object], value)


def decode(value: object, expected: object, *, depth: int = 0) -> object:
    if depth > 100:
        raise ValueError('Save nesting is too deep')
    if isinstance(expected, TypeAliasType):
        return decode(value, expected.__value__, depth=depth + 1)
    origin = get_origin(expected)
    arguments = cast(tuple[object, ...], get_args(expected))
    if origin in (UnionType, Union):
        for option in arguments:
            try:
                return decode(value, option, depth=depth + 1)
            except (ValueError, TypeError):
                pass
        raise ValueError(f'Save value does not match {expected}')
    if origin is Literal:
        if any(type(value) is type(option) and value == option for option in arguments):
            return value
        raise ValueError('Invalid literal in save')
    if expected is type(None) and value is None:
        return None
    if expected in (str, bool, int):
        if type(value) is expected:
            return value
        raise ValueError(f'Expected {expected} in save')
    if expected is float:
        if type(value) in (int, float) and math.isfinite(cast(float, value)):
            return float(cast(float, value))
        raise ValueError('Expected a finite number in save')
    if expected in (bytes, memoryview):
        if not isinstance(value, str):
            raise ValueError('Expected base64 data in save')
        raw = base64.b64decode(value, validate=True)
        return memoryview(raw) if expected is memoryview else raw
    if expected is Path:
        if not isinstance(value, str):
            raise ValueError('Expected path text in save')
        return Path(value)
    if isinstance(expected, type) and issubclass(expected, Enum):
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ValueError('Invalid enum value in save')
        return expected(value)
    if isinstance(expected, type) and is_dataclass(expected):
        record = _object(value)
        if set(record) != {'type', 'fields'} or record['type'] != expected.__name__:
            raise ValueError(f'Expected {expected.__name__} record')
        members = _object(record['fields'])
        names = {item.name for item in fields(expected) if item.init}
        if set(members) != names:
            raise ValueError(f'Incorrect fields for {expected.__name__}')
        hints = _hints(expected)
        return expected(**{name: decode(item, hints[name], depth=depth + 1)
                           for name, item in members.items()})
    if origin in (list, tuple, set, frozenset):
        items = _array(value)
        if origin is tuple and not (len(arguments) == 2 and arguments[1] is Ellipsis):
            if len(items) != len(arguments):
                raise ValueError('Incorrect tuple length in save')
            decoded = [decode(item, kind, depth=depth + 1) for item, kind in zip(items, arguments)]
        else:
            decoded = [decode(item, arguments[0], depth=depth + 1) for item in items]
        if origin is list:
            return decoded
        if origin is tuple:
            return tuple(decoded)
        result = set(decoded)
        if len(result) != len(decoded):
            raise ValueError('Duplicate set entry in save')
        return frozenset(result) if origin is frozenset else result
    if origin is dict:
        result_dict: dict[object, object] = {}
        for pair in _array(value):
            entry = _array(pair)
            if len(entry) != 2:
                raise ValueError('Invalid dictionary entry in save')
            key = decode(entry[0], arguments[0], depth=depth + 1)
            if key in result_dict:
                raise ValueError('Duplicate dictionary key in save')
            result_dict[key] = decode(entry[1], arguments[1], depth=depth + 1)
        return result_dict
    raise ValueError(f'Unsupported save schema: {expected}')
