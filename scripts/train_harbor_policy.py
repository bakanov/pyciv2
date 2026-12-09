#!/usr/bin/env python3
"""Train six economic weights by paired search, then evaluate the frozen winner separately."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
import os
import sys
from multiprocessing import get_context
from pathlib import Path
from random import Random
from statistics import mean

if __name__ == '__main__' and 'pre-audit' in sys.argv[1:]:
    os.environ['HARBOR_PRE_AUDIT'] = '1'

from harbor_trials import ROOT, catalog, rollout

ARTIFACT = ROOT / 'C7/civ3_ai/harbor_policy_learned.json'
REPORT = ROOT / 'research/harbor-policy'
SEARCH = tuple(range(10000, 10016))
SELECTION = tuple(range(20000, 20032))
HELD_OUT = tuple(range(30000, 30064))
CONFIRMATION = tuple(range(40000, 40192))  # Extended replication with the same frozen weights.
assert len(set(SEARCH + SELECTION + HELD_OUT + CONFIRMATION)) == sum(
    map(len, (SEARCH, SELECTION, HELD_OUT, CONFIRMATION)))
TURNS = 22  # Complete the initial funding cycle and at least two production reviews.


def dump(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def key(weights):
    return sha256(json.dumps(weights, sort_keys=True).encode()).hexdigest()[:12]


def initial_population():
    from openciv3.harbor_policy import BOUNDS, HANDWRITTEN
    rng = Random(774901)
    base = asdict(HANDWRITTEN)
    population = [base]
    for name in BOUNDS:
        population.extend({**base, name: edge} for edge in BOUNDS[name])
    # Latin hypercube stratification covers each weight's range in 24 bands.
    sampled = [{} for _ in range(24)]
    for name, (lo, hi) in BOUNDS.items():
        levels = [round(lo + (i + rng.random()) / len(sampled) * (hi - lo)) for i in range(len(sampled))]
        rng.shuffle(levels)
        for candidate, level in zip(sampled, levels):
            candidate[name] = level
    return population + sampled


def task(args):
    label, weights, seed = args
    return label, rollout(seed, TURNS, weights)


def run_batch(pool, profiles, seeds):
    jobs = [(label, weights, seed) for seed in seeds for label, weights in profiles.items()]
    grouped = {label: [] for label in profiles}
    for label, row in pool.map(task, jobs, chunksize=4):
        grouped[label].append(row)
    return grouped


def ranking(grouped):
    return sorted(grouped, key=lambda k: (-mean(row['score'] for row in grouped[k]), k))


def leaderboard(grouped):
    return [{'id': label, 'mean': round(mean(row['score'] for row in grouped[label]), 3)}
            for label in ranking(grouped)]


def train(pool):
    all_weights = {key(w): w for w in initial_population()}
    print(f'Searching {len(all_weights)} policies on {len(SEARCH)} common boards', flush=True)
    screening = run_batch(pool, all_weights, SEARCH)
    short = ranking(screening)[:6]
    from openciv3.harbor_policy import HANDWRITTEN
    baseline = key(asdict(HANDWRITTEN))
    finalists = {name: all_weights[name] for name in dict.fromkeys((*short, baseline))}
    print('Screening leaders', leaderboard(screening)[:4], flush=True)
    print(f'Selecting on {len(SELECTION)} fresh training boards', flush=True)
    selection = run_batch(pool, finalists, SELECTION)
    winner = ranking(selection)[0]
    dump(REPORT / 'training.json', dict(turns=TURNS, search_seeds=SEARCH, selection_seeds=SELECTION,
        weights=all_weights, screening=leaderboard(screening), selection=leaderboard(selection),
        winner=winner, finalist_per_seed={k: [r['score'] for r in rows] for k, rows in selection.items()}))
    dump(ARTIFACT, dict(version=1, model_id=f'harbor-paired-v1-{winner}', weights=finalists[winner],
                         training={'method':'paired search and disjoint finalist selection',
                                   'turns':TURNS, 'candidates':len(all_weights), 'selection_boards':len(SELECTION)}))
    print('Frozen model', ARTIFACT.read_text(), flush=True)


def aggregate(rows):
    numeric = sorted({k for row in rows for k in row if k not in ('focus', 'merchant', 'seed')})
    return {field: round(sum(row.get(field, 0) for row in rows) / len(rows), 3) for field in numeric}


def compare(rows, reference):
    assert [r['seed'] for r in rows] == [r['seed'] for r in reference]
    diffs = [round(r['score'] - old['score'], 3) for r, old in zip(rows, reference)]
    rng = Random(3309)
    samples = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(2000))
    return dict(n=len(diffs), change=round(mean(diffs), 3),
                paired_bootstrap95=[round(samples[i], 3) for i in (49, 1949)],
                wins=sum(d > .001 for d in diffs), ties=sum(abs(d) <= .001 for d in diffs),
                losses=sum(d < -.001 for d in diffs))


def evaluate(pool):
    if not ARTIFACT.exists():
        raise FileNotFoundError('Train a model before evaluating it')
    from openciv3.harbor_policy import HANDWRITTEN, learned_model
    model_id, learned = learned_model(ARTIFACT)
    profiles = {'handwritten': asdict(HANDWRITTEN), 'learned': asdict(learned)}
    grouped = run_batch(pool, profiles, HELD_OUT)
    original = json.loads((REPORT / 'pre-audit.json').read_text())
    if original['turns'] != TURNS or [r['seed'] for r in original['rows']] != list(HELD_OUT):
        raise ValueError('Pre-audit comparator uses a different evaluation protocol')
    grouped['pre_audit'] = original['rows']
    by_role = {}
    for role, mask in [('all', lambda _: True), ('merchant', lambda r: r['merchant']),
                       ('ordinary', lambda r: not r['merchant'])]:
        selected = {k: [r for r in rows if mask(r)] for k, rows in grouped.items()}
        by_role[role] = dict(means={k: aggregate(rows) for k, rows in selected.items()},
            learned_vs_handwritten=compare(selected['learned'], selected['handwritten']),
            handwritten_vs_original=compare(selected['handwritten'], selected['pre_audit']),
            learned_vs_original=compare(selected['learned'], selected['pre_audit']))
    dump(REPORT / 'heldout.json', dict(model_id=model_id, turns=TURNS,
        seeds=HELD_OUT, results=by_role, rows={k: grouped[k] for k in profiles}))
    print(json.dumps({role: {k: v for k,v in data.items() if k != 'means'}
                      for role, data in by_role.items()}, indent=2), flush=True)


def confirm(pool):
    from openciv3.harbor_policy import HANDWRITTEN, learned_model
    model_id, learned = learned_model(ARTIFACT)
    first = json.loads((REPORT / 'heldout.json').read_text())
    if model_id != first['model_id']:
        raise ValueError('Replication requires the identical frozen policy')
    grouped = run_batch(pool, {'handwritten': asdict(HANDWRITTEN), 'learned': asdict(learned)}, CONFIRMATION)
    results = {}
    for name, mask in [('all', lambda r: True), ('merchant', lambda r: r['merchant']),
                       ('ordinary', lambda r: not r['merchant'])]:
        selected = {k: [r for r in rows if mask(r)] for k, rows in grouped.items()}
        results[name] = dict(learned_vs_handwritten=compare(selected['learned'], selected['handwritten']),
                             means={k: aggregate(rows) for k, rows in selected.items()})
    dump(REPORT / 'replication.json', dict(model_id=model_id, seeds=CONFIRMATION, turns=TURNS,
         results=results, rows=grouped))
    print({name: row['learned_vs_handwritten'] for name, row in results.items()}, flush=True)


def original(pool):
    if not (os.environ.get('HARBOR_BASELINE_C7') or os.environ.get('HARBOR_PRE_AUDIT') == '1'):
        raise RuntimeError('Use the pre-audit command to load the archived engine')
    rows = run_batch(pool, {'pre_audit': None}, HELD_OUT)['pre_audit']
    dump(REPORT / 'pre-audit.json', dict(turns=TURNS, rows=rows))
    print('Recorded historical comparator.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['train','evaluate','pre-audit','replicate'])
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    if args.stage != 'pre-audit' and ('HARBOR_BASELINE_C7' in os.environ or os.environ.get('HARBOR_PRE_AUDIT') == '1'):
        parser.error('Do not use the historical engine for training or evaluating the current model.')
    catalog()
    with ProcessPoolExecutor(max_workers=args.jobs, mp_context=get_context('fork')) as pool:
        {'train':train,'evaluate':evaluate,'pre-audit':original,'replicate':confirm}[args.stage](pool)


if __name__ == '__main__':
    main()
