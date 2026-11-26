"""Read the Conquests SAV envelope and runtime GAME header."""
from dataclasses import dataclass
from pathlib import Path
from struct import iter_unpack, unpack_from

from .blast import decompress
from .rules import RuleCatalog
from .units import Unit
from .world import Overlay, Tile

_RULES_OFFSET = 562


@dataclass(frozen=True)
class LegacyGameHeader:
    victory_flags: int
    difficulty: int
    unit_count: int
    city_count: int
    colony_count: int
    victory_type: int
    winner: int
    turn: int
    year: int
    random_seed: int
    human_players: int
    remaining_players: int


@dataclass(frozen=True)
class LegacySave:
    embedded_rules: memoryview
    runtime: memoryview
    game: LegacyGameHeader

    @classmethod
    def load(cls, path: Path) -> 'LegacySave':
        return cls.from_bytes(path.read_bytes())

    @classmethod
    def from_bytes(cls, raw: bytes) -> 'LegacySave':
        if len(raw) >= 2 and raw[0] in (0, 1) and raw[1] in (4, 5, 6):
            raw = decompress(raw)
        if len(raw) < _RULES_OFFSET or not raw.startswith(b'CIV3'):
            raise ValueError('Expected a Civilization III save header')
        rules_size, = unpack_from('<i', raw, 38)
        runtime_offset = _RULES_OFFSET + rules_size
        if rules_size < 0 or runtime_offset > len(raw):
            raise ValueError('Embedded rules exceed the save bounds')
        data = memoryview(raw)
        runtime = data[runtime_offset:]
        if len(runtime) < 88 or not raw.startswith(b'GAME', runtime_offset):
            raise ValueError('Missing or truncated runtime GAME header')
        difficulty, = unpack_from('<i', runtime, 24)
        units, cities, colonies = unpack_from('<iii', runtime, 32)
        victory, winner = unpack_from('<ii', runtime, 52)
        turn, year, seed = unpack_from('<iii', runtime, 64)
        human, remaining = unpack_from('<II', runtime, 80)
        if min(units, cities, colonies, turn) < 0:
            raise ValueError('Negative count or turn in runtime GAME header')
        return cls(data[_RULES_OFFSET:runtime_offset], runtime, LegacyGameHeader(
            runtime[16], difficulty, units, cities, colonies, victory, winner,
            turn, year, seed, human, remaining,
        ))


@dataclass(frozen=True)
class LegacyMap:
    width: int
    height: int
    flags: int
    seed: int
    civilization_count: int
    civilization_distance: int
    world_size_id: int
    tiles: tuple[Tile, ...]
    explored_by: tuple[int, ...]


def _plgi_record_size(runtime: memoryview, offset: int) -> int:
    # Conquests writes two separately sized PLGI records, commonly back to back.
    if len(runtime) - offset < 8:
        raise ValueError('Truncated SAV PLGI header')
    length = int.from_bytes(runtime[offset + 4:offset + 8], 'little', signed=True)
    if length not in (4, 8) or length + 8 > len(runtime) - offset:
        raise ValueError('Invalid or truncated SAV PLGI payload')
    return length + 8


def _world_offset(save: LegacySave, rules: RuleCatalog) -> tuple[int, int]:
    runtime = save.runtime
    if len(runtime) < 856:
        raise ValueError('Truncated Conquests GAME record')
    continents, = unpack_from('<i', runtime, 300)
    if continents < 0:
        raise ValueError('Negative GAME continent count')
    offset = (856 + 4 * continents + 8 * len(rules.technologies)
              + 13 * len(rules.buildings) + 8 * len(rules.units))
    # Calendar and configuration records can precede WRLD.
    prefix = {b'DATE': 92, b'CNSL': 236, b'TUTR': 100, b'FAXX': 96}
    while offset < len(runtime):
        tag = bytes(runtime[offset:offset + 4])
        if tag == b'PLGI':
            offset += _plgi_record_size(runtime, offset)
        elif tag in prefix:
            offset += prefix[tag]
        elif bytes(runtime[offset + 8:offset + 12]) == b'CNSL':
            offset += 8
        else:
            break
    return offset, continents


def read_map(save: LegacySave, rules: RuleCatalog) -> LegacyMap:
    """Locate WRLD and TILE using the merged rules' GAME array lengths."""
    runtime = save.runtime
    offset, _ = _world_offset(save, rules)
    world = runtime[offset:offset + 242]
    if len(world) != 242 or bytes(world[:4]) != b'WRLD':
        raise ValueError('Missing or truncated WRLD record after GAME arrays. '
                         'Use the Conquests default BIQ from the installation that created this save.')
    height, distance, civs = unpack_from('<iii', world, 22)
    width, = unpack_from('<i', world, 42)
    if width <= 0 or width % 2 or height <= 0:
        raise ValueError('Invalid staggered-grid SAV map dimensions')
    seed, flags = unpack_from('<iI', world, 174)
    size_id, = unpack_from('<i', world, 238)
    tile_data = runtime[offset + 242:]
    count = width // 2 * height
    if count > len(tile_data) // 212:
        raise ValueError('Truncated SAV tile array')
    tiles: list[Tile] = []
    explored: list[int] = []
    for index in range(count):
        row = tile_data[index * 212:(index + 1) * 212]
        if bytes(row[:4]) != b'TILE':
            raise ValueError(f'Missing TILE header at index {index}')
        y, column = divmod(index, width // 2)
        resource, = unpack_from('<i', row, 12)
        tribe, city, colony, continent = unpack_from('<hhhh', row, 28)
        terrain = row[57]
        overlays = int.from_bytes(row[52:56], 'little') & 0xF00001FF
        mask, = unpack_from('<I', row, 84)
        tiles.append(Tile(column * 2 + y % 2, y, resource, row[20], row[21],
                          terrain & 15, terrain >> 4, continent, row[8], Overlay(overlays),
                          row[62], 0, city, colony, tribe, False, int(bool(row[40])), row[9]))
        explored.append(mask)
    return LegacyMap(width, height, flags, seed, civs, distance, size_id, tuple(tiles), tuple(explored))


def read_units(save: LegacySave, rules: RuleCatalog, offset: int,
               *, encoding: str = 'cp1252') -> tuple[tuple[Unit, ...], int]:
    """Decode the UNIT array at a runtime offset and return its ending offset."""
    runtime = save.runtime
    if not 0 <= offset <= len(runtime):
        raise ValueError('UNIT offset is outside the SAV runtime data')
    if save.game.unit_count > (len(runtime) - offset) // 480:
        raise ValueError('Truncated SAV unit array')
    units: list[Unit] = []
    transports: list[int] = []
    ids: set[int] = set()
    for index in range(save.game.unit_count):
        row = runtime[offset:offset + 480]
        if len(row) != 480 or bytes(row[:4]) != b'UNIT':
            raise ValueError(f'Missing or truncated UNIT record at index {index}')
        identifier, x, y, previous_x, previous_y, owner, nationality = unpack_from('<7i', row, 8)
        prototype, experience = unpack_from('<2i', row, 40)
        damage, movement, progress, job = unpack_from('<4i', row, 52)
        carrier, = unpack_from('<i', row, 72)
        if identifier < 0 or identifier in ids:
            raise ValueError(f'Invalid or duplicate SAV unit ID: {identifier}')
        if not 0 <= prototype < len(rules.units) or not 0 <= experience < len(rules.experience_levels):
            raise ValueError(f'Invalid prototype or experience for SAV unit {identifier}')
        if job != -1 and not 0 <= job < len(rules.worker_jobs):
            raise ValueError(f'Invalid worker job for SAV unit {identifier}')
        ids.add(identifier)
        unit_type = rules.units[prototype]
        name = bytes(row[92:152]).split(b'\0', 1)[0].decode(encoding, errors='replace')
        units.append(Unit(
            identifier, prototype, owner, nationality, name or unit_type.name,
            x, y, previous_x, previous_y, experience,
            rules.experience_levels[experience].base_hit_points + unit_type.hp_bonus - damage,
            unit_type.movement - movement / 3,
            worker_job=None if job == -1 else job, worker_progress=float(progress),
            fortified=bool(row[76] & 1),
        ))
        transports.append(carrier)
        offset += 480
        if row[472] & 2:
            extra = runtime[offset:offset + 56]
            if len(extra) != 56 or bytes(extra[:4]) != b'IDLS':
                raise ValueError(f'Missing or truncated IDLS for SAV unit {identifier}')
            offset += 56
    for unit, carrier in zip(units, transports, strict=True):
        if carrier > 0:
            if carrier == unit.id or carrier not in ids:
                raise ValueError(f'Invalid transport for SAV unit {unit.id}: {carrier}')
            unit.transported_by = carrier
    return tuple(units), offset


@dataclass(frozen=True)
class LegacyRelation:
    contact: bool
    war: bool
    refused_turns: int
    declarations: int
    sneak_attack: bool
    passage: bool
    protection: bool
    entries: tuple[tuple[int, int, int], ...]


@dataclass(frozen=True)
class LegacyLeader:
    slot: int
    civilization: int
    gold: int
    government: int
    anarchy_turns: int
    era: int
    beakers: int
    researching: int
    turns_researched: int
    spending: tuple[int, int, int]
    research_queue: tuple[int, ...]
    relations: tuple[LegacyRelation, ...]


def read_leaders(save: LegacySave, rules: RuleCatalog, offset: int,
                 continent_count: int) -> tuple[tuple[LegacyLeader, ...], int]:
    """Decode the 32-slot LEAD block and advance past variable-length tables."""
    runtime = save.runtime

    def take(size: int) -> memoryview:
        nonlocal offset
        if size < 0 or offset < 0 or size > len(runtime) - offset:
            raise ValueError('Truncated or invalid LEAD subrecord')
        start = offset
        offset += size
        return runtime[start:offset]

    if continent_count < 0 or len(rules.global_rules) != 1:
        raise ValueError('LEAD decoding requires a continent count and global rules')
    active_arrays_size = (
        11 * len(rules.buildings) + 6 * len(rules.units)
        + 2 * len(rules.global_rules[0].spaceship_parts)
        + 97 * len(rules.resources) + 20 * continent_count
    )
    result: list[LegacyLeader] = []
    for index in range(32):
        lead = take(412)
        if bytes(lead[:4]) != b'LEAD':
            raise ValueError(f'Missing LEAD header at index {index}')
        slot, civilization = unpack_from('<ii', lead, 8)
        gold1, gold2 = unpack_from('<ii', lead, 48)
        anarchy, government = unpack_from('<ii', lead, 136)
        era, beakers, researching, turns = unpack_from('<4i', lead, 224)
        luxury, science, tax = unpack_from('<3i', lead, 396)
        reputation = take(32 * 76)
        relations_data = take(2696)
        refusals = unpack_from('<32i', relations_data, 128)
        contacts = unpack_from('<32i', relations_data, 896)
        relations: list[LegacyRelation] = []
        for rival in range(32):
            deals, = unpack_from('<i', take(4))
            entries = tuple((kind, first, second) for kind, first, second in
                            iter_unpack('<iii', take(deals * 12)))
            treaties = {subtype for kind, subtype, _ in entries if kind == 0}
            declarations, = unpack_from('<i', reputation, rival * 76)
            sneak, = unpack_from('<i', reputation, rival * 76 + 20)
            relations.append(LegacyRelation(
                contacts[rival] > 0, bool(relations_data[512 + rival]), refusals[rival],
                declarations, sneak == 1, 2 in treaties, 1 in treaties, entries,
            ))
        if civilization != -1:
            take(active_arrays_size)
        queue_count, = unpack_from('<i', take(108), 104)
        queue = tuple(value for value, in iter_unpack('<i', take(queue_count * 4)))
        take(292)
        result.append(LegacyLeader(slot, civilization, gold1 + gold2, government, anarchy,
                                   era, beakers, researching, turns, (luxury, science, tax), queue, tuple(relations)))
    return tuple(result), offset


@dataclass(frozen=True)
class LegacyCitizen:
    mood_or_role: int
    worked_tile_index: int
    specialist_type: int
    nationality: int


@dataclass(frozen=True)
class LegacyCityBuilding:
    index: int
    year: int
    builder: int
    culture: int
    usable: bool


@dataclass(frozen=True)
class LegacyCity:
    identifier: int
    x: int
    y: int
    owner: int
    name: str
    food: int
    shields: int
    production_index: int
    production_type: int
    culture_by_slot: tuple[int, ...]
    citizens: tuple[LegacyCitizen, ...]
    buildings: tuple[LegacyCityBuilding, ...]


def read_city(save: LegacySave, offset: int,
              *, encoding: str = 'cp1252') -> tuple[LegacyCity | None, int]:
    """Read one CITY block, including obsolete entries that carry only a length."""
    runtime = save.runtime

    def take(size: int) -> memoryview:
        nonlocal offset
        if size < 0 or offset < 0 or size > len(runtime) - offset:
            raise ValueError('Truncated or invalid CITY subrecord')
        start = offset
        offset += size
        return runtime[start:offset]

    header = take(8)
    if bytes(header[:4]) != b'CITY':
        raise ValueError('Missing CITY header')
    length, = unpack_from('<i', header, 4)
    if length != 136:
        take(length)
        return None, offset

    offset -= 8
    row = take(556)
    identifier, x, y = unpack_from('<ihh', row, 8)
    food, shields, _, production, kind = unpack_from('<5i', row, 40)
    name = bytes(row[392:416]).split(b'\0', 1)[0].decode(encoding, errors='replace')
    culture = unpack_from('<32i', row, 224)
    if bytes(row[540:544]) != b'POPD':
        raise ValueError('Missing CITY population header')
    count, = unpack_from('<i', row, 552)
    citizen_data = take(count * 308)
    citizens: list[LegacyCitizen] = []
    for start in range(0, len(citizen_data), 308):
        citizen = citizen_data[start:start + 308]
        if bytes(citizen[:4]) != b'CTZN':
            raise ValueError('Missing CTZN header')
        mood, = unpack_from('<i', citizen, 272)
        specialist, nationality = unpack_from('<ii', citizen, 292)
        citizens.append(LegacyCitizen(mood, citizen[9], specialist, nationality))

    section = take(12)
    if bytes(section[:4]) != b'BINF':
        raise ValueError('Missing CITY building header')
    count, = unpack_from('<i', section, 8)
    entries = take(12 * count)
    tail = take(140)
    if bytes(tail[:4]) != b'BITM' or count > 256:
        raise ValueError('Invalid CITY building bitmap')
    buildings = tuple(
        LegacyCityBuilding(index, year, builder, total, bool(tail[8 + index // 8] & (1 << (index % 8))))
        for index, (year, builder, total) in enumerate(iter_unpack('<iii', entries))
        if builder != -1
    )
    return LegacyCity(identifier, x, y, row[16], name, food, shields, production, kind,
                      culture, tuple(citizens), buildings), offset


@dataclass(frozen=True)
class LegacyRuntime:
    map: LegacyMap
    leaders: tuple[LegacyLeader, ...]
    cities: tuple[LegacyCity, ...]
    units: tuple[Unit, ...]


def read_runtime(save: LegacySave, rules: RuleCatalog,
                 *, encoding: str = 'cp1252') -> LegacyRuntime:
    """Walk Conquests section boundaries without scanning for header text."""
    world = read_map(save, rules)
    runtime = save.runtime
    world_offset, continents = _world_offset(save, rules)
    leader_continents, = unpack_from('<h', runtime, world_offset + 8)
    offset = world_offset + 242 + 212 * len(world.tiles)
    airbases, locations, towers, outposts = unpack_from('<4i', runtime, 308)
    arrays = {
        b'CONT': (continents, 16, 4 * len(rules.resources)),
        b'AIBS': (airbases, 28, 0), b'VLOC': (locations, 24, 0),
        b'RADT': (towers, 24, 0), b'OUTP': (outposts, 24, 0),
        b'CLNY': (save.game.colony_count, 24, 0), b'PALV': (32, 156, 0),
    }
    fixed = {b'PEER': 32, b'DATE': 92, b'CNSL': 236,
             b'TUTR': 100, b'FAXX': 96}
    leaders: tuple[LegacyLeader, ...] = ()
    units: tuple[Unit, ...] = ()
    cities: list[LegacyCity] = []

    def take(size: int) -> memoryview:
        nonlocal offset
        if size < 0 or size > len(runtime) - offset:
            raise ValueError(f'Truncated SAV section at runtime offset {offset}')
        start = offset
        offset += size
        return runtime[start:offset]

    while offset < len(runtime):
        tag = bytes(runtime[offset:offset + 4])
        if tag in arrays:
            count, stride, tail = arrays[tag]
            if count <= 0:
                raise ValueError(f'Invalid SAV array count for {tag!r}')
            take(count * stride + tail)
        elif tag in fixed:
            take(fixed[tag])
        elif tag == b'PLGI':
            take(_plgi_record_size(runtime, offset))
        elif tag == b'LEAD' and not leaders:
            leaders, offset = read_leaders(save, rules, offset, leader_continents)
        elif tag == b'UNIT' and not units and save.game.unit_count:
            units, offset = read_units(save, rules, offset, encoding=encoding)
        elif tag == b'CITY':
            city, offset = read_city(save, offset, encoding=encoding)
            if city is not None:
                cities.append(city)
        elif tag == b'CTPG':
            length, = unpack_from('<I', take(8), 4)
            take(length)
        elif tag == b'HIST':
            count, = unpack_from('<I', take(12), 4)
            bytes_per_civ = 20 if runtime[17] & 32 else 16
            for _ in range(count):
                civs, = unpack_from('<I', take(12), 8)
                take(civs * bytes_per_civ)
        elif tag == b'RPLS':
            count, = unpack_from('<I', take(8), 4)
            for _ in range(count):
                turn = take(17)
                if bytes(turn[:4]) != b'RPLT':
                    raise ValueError('Missing RPLT record')
                events, = unpack_from('<I', turn, 13)
                for _ in range(events):
                    if bytes(take(18)[:4]) != b'RPLE':
                        raise ValueError('Missing RPLE record')
                    while take(1)[0]:
                        pass
        else:
            for padding, following in ((8, b'CNSL'), (256, b'PALV'), (4, b'PEER')):
                if bytes(runtime[offset + padding:offset + padding + 4]) == following:
                    take(padding)
                    break
            else:
                raise ValueError(f'Unknown SAV section {tag!r} at runtime offset {offset}')
    if not leaders or len(units) != save.game.unit_count or len(cities) != save.game.city_count:
        raise ValueError('SAV runtime sections do not match the GAME counts')
    return LegacyRuntime(world, leaders, tuple(cities), units)
