"""Measure time from a player desk request to fully priced, displayable quotations."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'C7'))

from civ3_console.harbor_exchange import PAGES, exchange
from civ3_console.native_api import advance, create_scenario_session, read_campaign_scenario
from civ3_console.session import ConsoleSession
from openciv3.harbor_trade import HarborMarket, enable_harbor_trade
from openciv3.savegame import load


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('campaign', type=Path, help='Python save or authored BIQ')
    parser.add_argument('--defaults', type=Path, help='Conquests base BIQ for authored scenarios')
    parser.add_argument('--civilization', default='Rome')
    parser.add_argument('--experimental-ai', action='store_true', help='Use the merchant launcher’s learned and handwritten roster')
    parser.add_argument('--all-venues', action='store_true', help='Also time selecting each reachable storefront')
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('At least one sample is required.')
    if args.campaign.suffix.lower() == '.biq':
        if args.defaults is None:
            parser.error('Provide the base rules using --defaults.')
        scenario = read_campaign_scenario(args.campaign, args.defaults, 0, None)
        session, _ = advance(create_scenario_session(scenario, args.civilization, 'Monarch'))
    else:
        session = ConsoleSession(load(args.campaign, allow_experimental=args.experimental_ai))
    if args.experimental_ai:
        from civ3_ai.experimental_ai import enable_experimental_ai
        from civ3_ai.league_ai import LeagueCivilizationAI
        if not isinstance(session.controller.ai, LeagueCivilizationAI):
            enable_experimental_ai(session.controller)
    game = session.game
    enable_harbor_trade(game)
    print(f'{game.world.width}×{game.world.height} map · {len(game.cities)} cities · {len(HarborMarket(game).markets)} markets')
    requests = [(page, -1, page) for page in PAGES]
    if args.all_venues:
        venues = exchange(session, 'shop')['venues']
        requests.extend(('shop', venue['id'], f"shop {venue['name']}") for venue in venues)
    for page, venue, label in requests:
        samples = []
        rows = 0
        for _ in range(args.repeats):
            start = perf_counter()
            view = exchange(session, page, venue=venue)
            elapsed = (perf_counter() - start) * 1000
            samples.append(elapsed)
            if isinstance(view['rows'], list):
                rows = len(view['rows'])
        print(f'{label:18s} {rows:5d} rows  {median(samples):7.1f} ms median  {max(samples):7.1f} ms maximum')


if __name__ == '__main__':
    main()
