"""Fresh charter-only evaluation with an explicit business-retention and replication gate."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from hashlib import sha256
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import mean

from harbor_trials import catalog
from openciv3.harbor_policy import HANDWRITTEN, HarborPolicy, learned_model
from train_harbor_policy import (ARTIFACT, REPORT, TURNS, aggregate, compare, dump, initial_population,
                                 key, leaderboard, ranking, run_batch)


OUT = REPORT / 'charter-challenge'
SCREEN = tuple(range(50000, 50032, 2))
SELECT = tuple(range(60000, 60064, 2))
FIRST = tuple(range(70000, 70096, 2))
REPEAT = tuple(range(80000, 80096, 2))
assert len(set(SCREEN + SELECT + FIRST + REPEAT)) == sum(map(len, (SCREEN, SELECT, FIRST, REPEAT)))


def design():
    model_id, learned = learned_model(ARTIFACT)
    pooled = asdict(learned)
    profiles = {key(w): w for w in initial_population()}
    # Cross treasury and industry styles with low-spread/high-turnover and high-spread/credit styles.
    for reserve, growth, industry in ((105,70,65), (145,80,85), (120,100,65), (155,85,110)):
        for credit, investment, markup in ((145,165,65), (95,140,95), (155,170,135), (130,185,165)):
            w = dict(reserve=reserve, growth=growth, industry=industry, credit=credit,
                     investment=investment, markup=markup)
            HarborPolicy(**w)
            profiles[key(w)] = w
    return dict(pooled_model=model_id, pooled=key(pooled), handwritten=key(asdict(HANDWRITTEN)),
        candidate_weights=profiles, turns=TURNS, screening_seeds=list(SCREEN), selection_seeds=list(SELECT),
        first_test_seeds=list(FIRST), replication_seeds=list(REPEAT), finalists=8, minimum_advantage=8,
        minimum_venue_income_fraction=.85, minimum_foreign_clearings_fraction=.85, minimum_financings_fraction=.75,
        interval='lower endpoint of deterministic paired 95% bootstrap interval on pooled 96 test boards',
        decision='pass selection gate, positive mean score change in each test panel against both baselines, '
                 'combined mean gain at least 8 and lower bound above zero against each baseline, '
                 'combined merchant business floors versus deployed model',
        fallback='if no selection finalist clears all gates, report best score on the blind test as diagnostic '
                 'and prohibit promotion',
        score='unchanged economic development objective in harbor_trials.py',
        script_sha256=sha256(Path(__file__).read_bytes()).hexdigest())


def business(rows):
    return {'venue_income': sum(r.get('fee_gold',0) + r.get('resale_gold',0) for r in rows),
            'foreign_clearings':sum(r.get('foreign_clearings',0) for r in rows),
            'financings':sum(r.get('financings',0) for r in rows)}


def retains(rows, pooled, d):
    totals, baseline = business(rows), business(pooled)
    return all(totals[k] >= d[f'minimum_{k}_fraction'] * baseline[k] for k in baseline)


def run(pool, d):
    import time
    start = time.monotonic()
    weights, pooled, hand = d['candidate_weights'], d['pooled'], d['handwritten']
    assert pooled in weights and hand in weights
    screen = run_batch(pool, weights, SCREEN)
    print(f'Screened {len(weights)} candidates on {len(SCREEN)} merchant boards', flush=True)
    rivals = [label for label in ranking(screen) if label not in (pooled, hand)][:d['finalists']]
    selection = run_batch(pool, {k:weights[k] for k in [pooled,hand,*rivals]}, SELECT)
    qualify = {k: (retains(selection[k],selection[pooled],d) and all(
        mean(r['score'] for r in selection[k]) - mean(r['score'] for r in selection[b]) >= d['minimum_advantage']
        for b in (pooled,hand))) for k in rivals}
    eligible = [k for k in ranking(selection) if k in rivals and qualify[k]]
    winner = eligible[0] if eligible else next(k for k in ranking(selection) if k in rivals)
    frozen = dict(id=winner, weights=weights[winner], passed_selection=bool(eligible),
                  selection_eligible=eligible, screening=leaderboard(screen), selection=leaderboard(selection))
    dump(OUT/'selection.json',frozen)
    print('Froze candidate before test panels', winner, 'selection gate',bool(eligible), flush=True)
    profiles = {'challenger':weights[winner], 'pooled':weights[pooled], 'handwritten':weights[hand]}
    first = run_batch(pool,profiles,FIRST)
    repeat = run_batch(pool,profiles,REPEAT)
    combined = {k:first[k]+repeat[k] for k in profiles}
    panels = {}
    for name,grouped in [('first',first),('replication',repeat),('combined',combined)]:
        assert all(r['merchant'] for values in grouped.values() for r in values)
        panels[name] = dict(comparisons={b:compare(grouped['challenger'],grouped[b]) for b in ('pooled','handwritten')},
                            business={k:business(rows) for k,rows in grouped.items()},
                            business_gate=retains(grouped['challenger'],grouped['pooled'],d),
                            means={k:aggregate(rows) for k,rows in grouped.items()})
    pass_panels = all(result['change'] > 0 for name in ('first','replication')
                      for result in panels[name]['comparisons'].values())
    pass_pooled = all(result['change'] >= d['minimum_advantage'] and result['paired_bootstrap95'][0] > 0
                      for result in panels['combined']['comparisons'].values())
    checks = dict(selection=bool(eligible), panels=pass_panels, gain_and_interval=pass_pooled,
                  merchant_business=panels['combined']['business_gate'])
    report = dict(id=winner, deployed_at_test=d['pooled_model'], protocol_sha256=sha256(
                  (OUT/'protocol.json').read_bytes()).hexdigest(), gates=checks,
                  passed_all=all(checks.values()), results=panels, rows=combined)
    dump(OUT/'test.json',report)
    print('Promotion gates',checks,'combined differences',panels['combined']['comparisons'],
          'elapsed seconds',round(time.monotonic()-start),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=['register','run'])
    parser.add_argument('--jobs',type=int,default=5)
    args = parser.parse_args()
    protocol = OUT/'protocol.json'
    if args.stage == 'register':
        if protocol.exists() and json.loads(protocol.read_text()) != design():
            raise ValueError('This protocol already exists with different settings')
        dump(protocol,design())
        print(sha256(protocol.read_bytes()).hexdigest())
        return
    d = json.loads(protocol.read_text())
    if d != design():
        raise ValueError('Candidate set or gates changed after registration')
    catalog()
    with ProcessPoolExecutor(max_workers=args.jobs,mp_context=get_context('fork')) as pool:
        run(pool,d)


if __name__ == '__main__':
    main()
