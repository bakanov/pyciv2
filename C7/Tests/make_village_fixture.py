"""Seed the shared desktop village smoke test and older native checkpoints."""

from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
from struct import pack

from civ3_console.native_api import advance, create_session, execute
from openciv3.cities import CITY_FOUNDING_LIMIT, City
from openciv3.city_founding import can_found_city, found_city
from openciv3.city_production import create_city_unit
from openciv3.game_state import GameState
from openciv3.savegame import save
from openciv3.unit_rules import UnitOrder
from openciv3.units import Unit
from openciv3.visibility import update_visibility


def add_settler(game: GameState, capital: City, avoid: tuple[int, int] | None = None) -> Unit:
    prototype = next(i for i, unit in enumerate(game.scenario.rules.units)
                     if unit.orders & UnitOrder.BUILD_CITY and capital.owner in unit.available_to)
    settler = create_city_unit(game, capital, prototype)
    for tile in game.world.tiles:
        point = tile.x, tile.y
        if point in game.ownership or (avoid is not None and (point == avoid or
                any((n.x, n.y) == avoid for n in game.world.neighbors(tile)))):
            continue
        settler.x = settler.previous_x = tile.x
        settler.y = settler.previous_y = tile.y
        if can_found_city(game, settler):
            return settler
    raise ValueError('The fixture has no free settlement site')


def make_fixture(output: Path) -> None:
    session, _ = advance(create_session('Rome', 'Chieftain'))
    session, _ = execute(session, 'found Rome')
    game = session.game
    capital = next(city for city in game.cities if city.owner == game.human_player)
    for number in range(2, CITY_FOUNDING_LIMIT + 1):
        found_city(game, add_settler(game, capital), f'Colony {number}', rng=session.controller.rng)
    first = add_settler(game, capital)
    second = add_settler(game, capital, (first.x, first.y))
    game.visibility = update_visibility(game.world, game.cities, game.units, game.scenario.rules,
                                        game.ownership, game.visibility)
    output.mkdir(parents=True, exist_ok=True)
    position = output / 'village-start.c7py'
    save(session.controller, position)

    prior = json.loads(gzip.decompress(position.read_bytes()))
    fields = prior['snapshot']['fields']['game']['fields']
    fields.pop('city_foundings')
    for row in fields['cities']:
        row['fields'].pop('is_village')
    snapshot = gzip.compress(json.dumps(prior).encode(), mtime=0)
    commands = f'select {first.id}\nfound Legacy Colony\n'.encode()
    header = b'OPENCV3\0' + pack('<II', 2, len(snapshot)) + snapshot
    (output / 'legacy-sixth-city.c7s').write_bytes(header + commands)
    # The third specialist choice in these rules was Scientist under the first village economy.
    village = (f'@settlements:1\nselect {first.id}\nfound Legacy Village\n'
               f'citizen {game.next_city_id} 0 2\n').encode()
    (output / 'legacy-village-economy.c7s').write_bytes(header + village)
    village = f'@settlements:2\nselect {first.id}\nfound Legacy Borders\n'.encode()
    (output / 'legacy-village-borders.c7s').write_bytes(header + village)
    print(json.dumps({'first': first.id, 'second': second.id, 'city_id': game.next_city_id}))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    make_fixture(parser.parse_args().output)
