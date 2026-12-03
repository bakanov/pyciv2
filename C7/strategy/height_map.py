"""Seeded eight-octave height fields, independent of any renderer."""
from dataclasses import dataclass
from functools import cached_property
from itertools import accumulate
from math import cos, isfinite, pi, sin

from strategy.noise import OpenSimplexNoise

NOISE_WIDTH = 128
NOISE_HEIGHT = 64


@dataclass
class HeightMap:
    seed: int
    width: int
    height: int
    scale: float
    wrap_x: bool = True
    wrap_y: bool = False
    force_low_poles: bool = True
    _tiles_per_cell_x: float = 0.0
    _tiles_per_cell_y: float = 0.0
    values: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        width, height, scale = self.width, self.height, self.scale
        wrap_x, wrap_y, force_low_poles = self.wrap_x, self.wrap_y, self.force_low_poles
        if width < 2 or height < 2 or not isfinite(scale) or scale <= 0:
            raise ValueError('Height map needs dimensions >= 2 and a positive finite scale')
        self._tiles_per_cell_x = width / NOISE_WIDTH
        self._tiles_per_cell_y = height / NOISE_HEIGHT
        noise = OpenSimplexNoise(self.seed)
        raw = [self.sample(noise, x, y, scale, wrap_x, wrap_y, force_low_poles)
               for x in range(NOISE_WIDTH) for y in range(NOISE_HEIGHT)]
        low, high = min(raw), max(raw)
        span = high - low
        self.values = tuple(int(max(0.0, min(1.0, (value - low) / span)) * 255) for value in raw) if span else (0,) * len(raw)

    @staticmethod
    def sample(noise: OpenSimplexNoise, x: int, y: int, scale: float,
               wrap_x: bool, wrap_y: bool, force_low_poles: bool) -> float:
        x_radius, y_radius = NOISE_WIDTH / (pi * 2), NOISE_HEIGHT / (pi * 2)
        theta_x, theta_y = x / NOISE_WIDTH * (pi * 2), y / NOISE_HEIGHT * (pi * 2)
        amplitude = 1.0
        frequency = 1.0
        value = 0.0
        for octave in range(8):
            octave_scale = scale * frequency
            offset = octave * 1000
            point: list[float] = []
            if not (wrap_x or wrap_y):
                point = [1000 + octave_scale * x + offset, 1000 + octave_scale * y + offset]
            elif wrap_x and wrap_y:
                point = [1000 + octave_scale * x_radius * sin(theta_x) + offset,
                         1000 + octave_scale * x_radius * cos(theta_x) + offset,
                         1000 + octave_scale * y_radius * sin(theta_y) + offset,
                         1000 + octave_scale * y_radius * cos(theta_y) + offset]
            elif wrap_y:
                point = [1000 + octave_scale * y_radius * sin(theta_y) + offset,
                         1000 + octave_scale * y_radius * cos(theta_y) + offset,
                         1000 + octave_scale * x + offset]
            else:
                point = [1000 + octave_scale * x_radius * sin(theta_x) + offset,
                         1000 + octave_scale * x_radius * cos(theta_x) + offset,
                         1000 + octave_scale * y + offset]
            value += noise.evaluate(point) * amplitude
            amplitude *= 0.5
            frequency *= 2
        if not wrap_y and force_low_poles:
            distance = abs(y / (NOISE_HEIGHT - 1) - 0.5) * 2.0
            value *= 1.0 - distance * distance
        return value

    def get_height(self, x: int, y: int) -> int:
        if not 0 <= x < self.width or not 0 <= y < self.height:
            raise ValueError('Height coordinate is outside the map')
        return self.values[int(x / self._tiles_per_cell_x) * NOISE_HEIGHT + int(y / self._tiles_per_cell_y)]

    @cached_property
    def _height_counts_below(self) -> tuple[int, ...]:
        histogram = [0] * 256
        for x in range(self.width):
            for y in range(self.height):
                histogram[self.get_height(x, y)] += 1
        return tuple(accumulate(histogram, initial=0))

    def find_sea_level(self, percent_water: int) -> int:
        if not 0 <= percent_water <= 100:
            raise ValueError('Water coverage must be between 0 and 100')
        counts_below = self._height_counts_below
        low, high, threshold = 0, 255, 128
        total = self.width * self.height
        for _ in range(8):
            percent = counts_below[threshold] * 100 // total
            if percent < percent_water:
                low = threshold
            else:
                high = threshold
            threshold = (low + high) // 2
            if low >= high - 1:
                break
        return threshold
