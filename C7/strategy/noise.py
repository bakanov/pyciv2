"""Typed public-domain OpenSimplex noise in two, three, and four dimensions.

See _noise_tables.py for attribution and the public-domain dedication.
No rendering or native numerical extension is required.
"""
from collections.abc import Sequence
from dataclasses import dataclass, field as dataclass_field
from math import floor

from . import _noise_tables as tables
from .wrapping import wrapping_add, wrapping_mul

_STRETCH = {2: -0.211324865405187, 3: -1.0 / 6.0, 4: -0.138196601125011}
_SQUISH = {2: 0.366025403784439, 3: 1.0 / 3.0, 4: 0.309016994374947}
_NORM = {2: 1.0 / 47.0, 3: 1.0 / 103.0, 4: 1.0 / 30.0}
_GRADIENTS = {2: tables.GRADIENTS_2, 3: tables.GRADIENTS_3, 4: tables.GRADIENTS_4}


@dataclass(frozen=True)
class _Contribution:
    offset: tuple[float, ...]
    lattice: tuple[int, ...]


def _lookup(dimension: int, bases: tuple[tuple[int, ...], ...], points: tuple[int, ...],
            pairs: tuple[int, ...]) -> dict[int, tuple[_Contribution, ...]]:
    width = dimension + 1
    stride = dimension * dimension
    contributions: list[tuple[_Contribution, ...]] = []
    for start in range(0, len(points), stride):
        data = bases[points[start]] + points[start + 1:start + stride]
        row: list[_Contribution] = []
        for index in range(0, len(data), width):
            lattice = data[index + 1:index + width]
            row.append(_Contribution(tuple(-axis - data[index] * _SQUISH[dimension] for axis in lattice), lattice))
        contributions.append(tuple(row))
    return {pairs[index]: contributions[pairs[index + 1]] for index in range(0, len(pairs), 2)}


_LOOKUPS = {
    2: _lookup(2, tables.BASE_2, tables.POINTS_2, tables.LOOKUP_2),
    3: _lookup(3, tables.BASE_3, tables.POINTS_3, tables.LOOKUP_3),
    4: _lookup(4, tables.BASE_4, tables.POINTS_4, tables.LOOKUP_4),
}


def _signed64(value: int) -> int:
    return value


def _sum(values: Sequence[float]) -> float:
    # Python's compensated built-in sum changes rounding from C#'s additions.
    result = 0.0
    for value in values:
        result += value
    return result


@dataclass
class OpenSimplexNoise:
    seed: int
    permutation: list[int] = dataclass_field(default_factory=list)

    def __post_init__(self) -> None:
        seed = self.seed
        source = list(range(256))
        self.permutation = [0] * 256
        for _ in range(3):
            seed = _signed64(wrapping_add(wrapping_mul(seed, 6364136223846793005), 1442695040888963407))
        for index in range(255, -1, -1):
            seed = _signed64(wrapping_add(wrapping_mul(seed, 6364136223846793005), 1442695040888963407))
            # C# uses signed remainder and then corrects a negative remainder.
            selected = _signed64(seed + 31) % (index + 1)
            self.permutation[index] = source[selected]
            source[selected] = source[index]

    def evaluate(self, coordinates: list[float]) -> float:
        dimension = len(coordinates)
        if dimension not in _STRETCH:
            raise ValueError('OpenSimplex noise requires 2, 3 or 4 coordinates')
        stretch = _sum(coordinates) * _STRETCH[dimension]
        stretched = tuple(axis + stretch for axis in coordinates)
        cell = tuple(floor(axis) for axis in stretched)
        squish = sum(cell) * _SQUISH[dimension]
        delta = tuple(axis - (base + squish) for axis, base in zip(coordinates, cell))
        inside = tuple(axis - base for axis, base in zip(stretched, cell))
        total = _sum(inside)
        x, y = inside[:2]
        key = 0
        if dimension == 2:
            key = int(x - y + 1) | int(total) << 1 | int(total + y) << 2 | int(total + x) << 4
        elif dimension == 3:
            z = inside[2]
            key = (int(y - z + 1) | int(x - y + 1) << 1 | int(x - z + 1) << 2
                   | int(total) << 3 | int(total + z) << 5 | int(total + y) << 7 | int(total + x) << 9)
        else:
            z, w = inside[2:]
            key = (int(z - w + 1) | int(y - z + 1) << 1 | int(y - w + 1) << 2
                   | int(x - y + 1) << 3 | int(x - z + 1) << 4 | int(x - w + 1) << 5
                   | int(total) << 6 | int(total + w) << 8 | int(total + z) << 11
                   | int(total + y) << 14 | int(total + x) << 17)
        value = 0.0
        gradient = _GRADIENTS[dimension]
        for contribution in _LOOKUPS[dimension].get(key, ()):
            distances = tuple(axis + offset for axis, offset in zip(delta, contribution.offset))
            attenuation = 2.0
            for distance in distances:
                attenuation -= distance * distance
            if attenuation <= 0:
                continue
            index = 0
            for base, offset in zip(cell, contribution.lattice):
                index = self.permutation[(index + base + offset) & 0xff]
            gradient_index = index % 24 * 3 if dimension == 3 else index & (0x0e if dimension == 2 else 0xfc)
            part = _sum(tuple(gradient[gradient_index + axis] * distance for axis, distance in enumerate(distances)))
            attenuation *= attenuation
            value += attenuation * attenuation * part
        return value * _NORM[dimension]
