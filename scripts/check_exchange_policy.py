#!/usr/bin/env python3
"""Compare Rust-fitted and Python-fitted profiles on fresh Python economic rounds."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import json
from pathlib import Path

from harbor_trials import build_trial, rollout
from train_harbor_policy import ARTIFACT, aggregate, compare
from openciv3.harbor_policy import HANDWRITTEN, learned_model
from openciv3.trade_infrastructure import install_trade_infrastructure


def wallet_gold(game, owner):
    return sum(wallet.balance for (trader, _), wallet in game.harbor_trade.wallets.items() if trader == owner)


def trial(job):
    label, weights, seed, turns = job
    position = build_trial(seed)
    game, owner, _, _ = position
    install_trade_infrastructure(game)
    opening_gold = wallet_gold(game, owner)
    result = rollout(seed, turns, weights, position=position)
    result['market_gold'] = wallet_gold(game, owner) - opening_gold
    result['score'] += result['market_gold']
    return label, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=52020)
    parser.add_argument('--seeds', type=int, default=24)
    parser.add_argument('--turns', type=int, default=22)
    parser.add_argument('--workers', type=int, default=2)
    args = parser.parse_args()
    if min(args.seeds, args.turns, args.workers) < 1:
        parser.error('Choose positive seed, turn, and worker counts')

    rust_id, rust_policy = learned_model(args.model)
    python_id, python_policy = learned_model(ARTIFACT)
    policies = {'handwritten': HANDWRITTEN, 'rust_fitted': rust_policy, 'python_fitted': python_policy}
    seeds = list(range(args.seed, args.seed + args.seeds))
    jobs = [(label, asdict(policy), seed, args.turns) for seed in seeds for label, policy in policies.items()]
    rows = {label: [] for label in policies}
    with ProcessPoolExecutor(args.workers) as pool:
        for label, result in pool.map(trial, jobs, chunksize=3):
            rows[label].append(result)

    result = {
        'rust_model': rust_id, 'python_model': python_id, 'turns': args.turns, 'seeds': seeds,
        'score': 'Python economic score including net local venue gold',
        'means': {label: aggregate(values) for label, values in rows.items()},
        'comparison': {label: compare(values, rows['handwritten']) for label, values in rows.items()
                       if label != 'handwritten'},
        'results_by_seed': rows,
    }
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result['comparison'], indent=2))


if __name__ == '__main__':
    main()
