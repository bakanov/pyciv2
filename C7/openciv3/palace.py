"""Palace configuration and scene-local placement rules, independent of Godot."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .text_encoding import read_civ3_text


@dataclass(frozen=True)
class PalaceBuilding:
    index: int
    texture: str
    prerequisites: frozenset[int]
    x: int = 0
    y: int = 0


@dataclass(frozen=True)
class PalaceCulture:
    name: str
    buildings: tuple[PalaceBuilding, ...]
    normal: str
    hover: str
    pressed: str


def parse_palace(text: str) -> tuple[PalaceCulture, ...]:
    """Read Civ3 section order and left-to-right prerequisite indices.

    Missing coordinate entries retain the legacy (0, 0) default. Malformed
    counts, bit strings or icon lists fail before a partial configuration leaks
    into the view. Comments and blank lines do not count as records.
    """
    sections: dict[str, list[str]] = {}
    current = ''
    for raw in text.splitlines():
        line = raw.split(';')[0].strip()
        if not line:
            continue
        if line.startswith('#'):
            if line == '#COMMENT':
                current = ''
                continue
            if line in sections:
                raise ValueError(f'Duplicate palace section: {line}')
            current = line
            sections[current] = []
        elif current:
            records = sections[current]
            records.append(line)
            sections[current] = records

    xcoords = [int(value) for value in sections.get('#PV_SPRITE_XLOCS', [])]
    ycoords = [int(value) for value in sections.get('#PV_SPRITE_YLOCS', [])]

    def texture(path: str) -> str:
        return 'Art/PalaceView/' + path.replace('\\', '/')

    cultures: list[PalaceCulture] = []
    for section, lines in sections.items():
        if not section.startswith('#PVFNAME_'):
            continue
        name = section.removeprefix('#PVFNAME_')
        if not lines:
            raise ValueError(f'Missing palace building count for {name}')
        count = int(lines[0])
        if not 1 <= count <= 32 or len(lines) != count + 1:
            raise ValueError(f'Invalid palace building count for {name}')
        rules = sections.get('#PVRULES_' + name, [])
        if len(rules) > count:
            raise ValueError(f'Too many palace rules for {name}')
        icons = sections.get('#PVICONS_' + name, [])
        if len(icons) != 3:
            raise ValueError(f'Expected three palace button textures for {name}')
        buildings: list[PalaceBuilding] = []
        for index, path in enumerate(lines[1:]):
            rule = rules[index] if index < len(rules) else ''
            if rule.replace('0', '').replace('1', ''):
                raise ValueError(f'Invalid palace prerequisite bits for {name}, building {index}')
            required = frozenset(i for i in range(len(rule)) if rule[i] == '1')
            if any(i >= count for i in required):
                raise ValueError(f'Unknown palace prerequisite for {name}, building {index}')
            has_coords = index < len(xcoords) and index < len(ycoords)
            buildings.append(PalaceBuilding(index, texture(path), required,
                                            xcoords[index] if has_coords else 0,
                                            ycoords[index] if has_coords else 0))
        cultures.append(PalaceCulture(name.lower(), tuple(buildings), texture(icons[0]),
                                      texture(icons[1]), texture(icons[2])))
    if not cultures:
        raise ValueError('No palace cultures in configuration')
    return tuple(cultures)


def load_palace(path: Path, encoding: str | None = None) -> tuple[PalaceCulture, ...]:
    return parse_palace(read_civ3_text(path, encoding, errors='strict'))


def available_palace_buildings(culture: PalaceCulture, occupied: set[int]) -> list[PalaceBuilding]:
    return [building for building in culture.buildings
            if building.index not in occupied and building.prerequisites <= occupied]


@dataclass
class PalaceState:
    """Retain selected art across culture switches; indices are shared globally."""
    cultures: tuple[PalaceCulture, ...]
    active: str = ''
    assigned: list[PalaceBuilding] = field(default_factory=list)
    pending: PalaceBuilding | None = None

    def __post_init__(self) -> None:
        if not self.cultures:
            raise ValueError('A palace needs at least one culture')
        self.activate(self.active or self.cultures[0].name)

    def activate(self, name: str) -> None:
        if not any(culture.name == name for culture in self.cultures):
            raise ValueError(f'Unknown palace culture: {name}')
        self.active = name
        # Do not leave a ghost of the previous culture under a switch button.
        self.pending = None

    def available(self) -> tuple[PalaceBuilding, ...]:
        occupied = {building.index for building in self.assigned}
        culture = next(culture for culture in self.cultures if culture.name == self.active)
        return tuple(available_palace_buildings(culture, occupied))

    def hover(self, x: float, y: float, size: Callable[[str], tuple[int, int]]) -> PalaceBuilding | None:
        self.pending = None
        for building in self.available():
            width, height = size(building.texture)
            if building.x <= x < building.x + width and building.y <= y < building.y + height:
                self.pending = building
                break
        return self.pending

    def place(self) -> bool:
        if self.pending is None or self.pending not in self.available():
            self.pending = None
            return False
        self.assigned.append(self.pending)
        self.pending = None
        return True

    def layers(self) -> tuple[PalaceBuilding, ...]:
        return tuple(sorted(self.assigned, key=lambda building: building.index))
