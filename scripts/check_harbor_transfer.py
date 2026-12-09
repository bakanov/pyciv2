"""Measure the frozen economic policy on the separate player-facing Merchant Coast scenario."""
import argparse
import gzip
from io import BytesIO
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path

from harbor_trials import ROOT, holdings, rollout
from openciv3.harbor_policy import HANDWRITTEN, learned_model
from openciv3.savegame import MAX_SAVE_BYTES, loads
from train_harbor_policy import dump, REPORT, TURNS


def transfer(board: Path):
    model_id, learned = learned_model()
    profiles = {'learned': asdict(learned), 'handwritten': asdict(HANDWRITTEN)}
    raw = board.read_bytes()
    with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
        envelope = stream.read(MAX_SAVE_BYTES + 1)
    initial = loads(envelope).game
    owners = sorted({city.owner for city in initial.cities})
    receipts = {}
    for owner in owners:
        seat = initial.scenario.civilizations[owner].name
        receipts[seat] = {}
        for label, weights in profiles.items():
            state = loads(envelope).game
            state.observer_mode = True
            state.diplomacy.experimental = True
            merchant, = state.harbor_trade.merchants
            receipts[seat][label] = rollout(state.seed,TURNS,weights,position=(state,owner,merchant,None))
    return dict(model_id=model_id, board=board.name, board_sha256=sha256(raw).hexdigest(),
                position_sha256=sha256(envelope).hexdigest(),
                turns=TURNS, starting_balances={initial.scenario.civilizations[o].name:holdings(initial,o) for o in owners},
                results=receipts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board',type=Path,default=ROOT / 'scenarios/Merchant-Coast.c7py')
    results = transfer(parser.parse_args().board)
    dump(REPORT / 'merchant-coast.json', results)
    print(json.dumps({seat: {label: row['score'] for label, row in profiles.items()}
                      for seat, profiles in results['results'].items()}, indent=2))
