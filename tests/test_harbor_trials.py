"""Regression checks for the paired trade-policy research protocol."""
from dataclasses import asdict
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from harbor_trials import rollout
from openciv3.harbor_policy import HANDWRITTEN, HarborPolicy, learned_model
from train_harbor_policy import ARTIFACT, CONFIRMATION, HELD_OUT, REPORT, SEARCH, SELECTION, initial_population, key


class TradePolicyTrials(unittest.TestCase):
    def test_candidate_design_and_independent_partitions(self):
        population = initial_population()
        self.assertIn(asdict(HANDWRITTEN), population)
        self.assertEqual(len(population), len({key(w) for w in population}))
        all_seeds = SEARCH + SELECTION + HELD_OUT + CONFIRMATION
        self.assertEqual(len(set(all_seeds)), len(all_seeds))
        for weights in population:
            self.assertEqual(weights, asdict(HarborPolicy(**weights)))
        for partition in (SEARCH, SELECTION, HELD_OUT, CONFIRMATION):
            self.assertEqual(len(partition)//2, sum(seed%2 == 0 for seed in partition))

    def test_economic_engine_is_repeatable_and_sensitive_to_the_candidate(self):
        kwargs = dict(seed=10002, turns=8)
        low = rollout(**kwargs, weights={'growth':45, 'industry':45})
        high = rollout(**kwargs, weights={'growth':190, 'industry':190})
        self.assertEqual(high, rollout(**kwargs, weights={'growth':190, 'industry':190}))
        self.assertNotEqual(low, high)
        self.assertEqual(low['focus'], high['focus'])

    def test_artifact_matches_winner_and_one_separate_evaluation_per_board(self):
        train = json.loads((REPORT / 'training.json').read_text())
        heldout = json.loads((REPORT / 'heldout.json').read_text())
        model_id, policy = learned_model(ARTIFACT)
        winner = train['selection'][0]['id']
        self.assertEqual(key(asdict(policy)), winner)
        self.assertEqual(heldout['model_id'], model_id)
        self.assertEqual(heldout['seeds'], list(HELD_OUT))
        for label in ('handwritten','learned'):
            self.assertEqual([r['seed'] for r in heldout['rows'][label]], list(HELD_OUT))

    def test_original_scenario_check_matches_archived_training_board(self):
        result = json.loads((REPORT / 'merchant-coast.json').read_text())
        board = ROOT / 'research/harbor-policy/Merchant-Coast-before-market-wallets.c7py'
        self.assertEqual(result['position_sha256'], sha256(gzip.decompress(board.read_bytes())).hexdigest())
        self.assertEqual(result['model_id'], learned_model()[0])
        self.assertEqual(set(result['results']), {'Rome','China','Korea','Carthage'})
