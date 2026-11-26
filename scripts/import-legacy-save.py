"""Convert a Conquests SAV or legacy OpenCiv3 save to a Python save."""
import argparse
from pathlib import Path
from random import Random
from zipfile import BadZipFile

from openciv3.legacy_import import load_legacy_game
from openciv3.legacy_json_save import load_legacy_json
from openciv3.savegame import save
from openciv3.turn_controller import HumanTurn, TurnController


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Conquests .sav or OpenCiv3 .json or .zip save')
    parser.add_argument('default_biq', type=Path, nargs='?', help='Conquests/conquests.biq, required for .sav inputs')
    parser.add_argument('output', type=Path, help='Destination .c7py file')
    parser.add_argument('--encoding', default='cp1252', help='Civilization III scenario text encoding')
    args = parser.parse_args()
    if args.output.suffix.lower() != '.c7py':
        parser.error('output must use the .c7py extension')
    if args.output.exists():
        parser.error('output already exists')
    kind = args.source.suffix.lower()
    if kind not in ('.sav', '.json', '.zip'):
        parser.error('source must use the .sav, .json, or .zip extension')
    if kind == '.sav' and args.default_biq is None:
        parser.error('Conquests .sav imports require the default BIQ path')
    if kind != '.sav' and args.default_biq is not None:
        parser.error('only Conquests .sav imports accept a default BIQ path')
    try:
        if kind == '.sav':
            game = load_legacy_game(args.source, args.default_biq, encoding=args.encoding)
        else:
            game = load_legacy_json(args.source, encoding=args.encoding)
        controller = TurnController(game, Random(game.seed))
        if not isinstance(controller.advance(), HumanTurn):
            raise ValueError('The source save must start at a human turn')
        save(controller, args.output, overwrite=False)
    except (ValueError, OSError, LookupError, BadZipFile) as error:
        parser.exit(1, f'Save import failed: {error}\n')
    print(f'Imported turn {game.turn}, {len(game.cities)} cities and {len(game.units)} units to {args.output}')


if __name__ == '__main__':
    main()
