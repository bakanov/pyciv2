"""Standalone unit rules and art replacements, formerly a Lua modifier."""
from collections.abc import Mapping
from copy import deepcopy
from functools import cache
from pathlib import Path

from .json_io import Json, read_object


# Merchant campaigns reuse bundled sprites for these additional prototypes.
MERCHANT_UNIT_SPRITES = {
    'Samurai': 'Medieval Infantry',
    'Rider': 'Knight',
    'Keshik': 'Horseman',
    'Swiss Mercenary': 'Pikeman',
    'Carrack': 'Galleon',
}


@cache
def _load_unit_art() -> Mapping[str, str]:
    path = Path('GameModes/standalone/unit-art.json')
    if not path.is_file():
        path = Path('C7') / path
    result: dict[str, str] = {}
    for unit, art in read_object(path).items():
        if not isinstance(art, str):
            raise ValueError(f'Invalid standalone art directory for {unit}')
        result[unit] = art
    return result


def replacement_art(name: str) -> str:
    art = _load_unit_art()
    fallback = MERCHANT_UNIT_SPRITES.get(name, name)
    replacement = art.get(name, art.get(fallback))
    if replacement is None:
        raise ValueError(f'No standalone art replacement for unit: {name}')
    return replacement


def standalone_ruleset(base: dict[str, Json]) -> dict[str, Json]:
    """Copy a base ruleset, retaining supported units and removing dead upgrades."""
    replacement_art_by_name = _load_unit_art()
    result = deepcopy(base)
    prototypes = result.get('unitPrototypes')
    if not isinstance(prototypes, list):
        raise ValueError('Ruleset must define a unitPrototypes array')
    supported: list[Json] = []
    for prototype in prototypes:
        if not isinstance(prototype, dict) or not isinstance(prototype.get('name'), str):
            raise ValueError('Each unit prototype must have a name')
        name = prototype['name']
        assert isinstance(name, str)
        replacement = replacement_art_by_name.get(name)
        if replacement is None:
            continue
        art = prototype.get('art')
        if not isinstance(art, dict):
            raise ValueError(f'Missing art definition for {name}')
        main_art = art.get('mainArt')
        pedia = art.get('pediaArt')
        if not isinstance(main_art, dict) or not isinstance(pedia, dict):
            raise ValueError(f'Incomplete art definition for {name}')
        main_art['defaultName'] = replacement
        pedia['large'] = 'art/civilopedia/icons/units/unit_large.png'
        pedia['small'] = 'art/civilopedia/icons/units/unit_small.png'
        upgrades = prototype.get('upgradesTo', [])
        if not isinstance(upgrades, list) or any(not isinstance(target, str) for target in upgrades):
            raise ValueError(f'Invalid upgrade list for {name}')
        prototype['upgradesTo'] = [
            target for target in upgrades if isinstance(target, str) and target in replacement_art_by_name
        ]
        supported.append(prototype)
    result['unitPrototypes'] = supported
    return result


def load_ruleset(project: Path, *, standalone: bool = False) -> dict[str, Json]:
    """Load the packaged JSON rules without executing a Lua interpreter."""
    rules = read_object(project / 'GameModes/civ3/ruleset.json')
    return standalone_ruleset(rules) if standalone else rules
