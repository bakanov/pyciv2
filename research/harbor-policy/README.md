# Harbor policy training and evaluation

The Python game uses a six-weight economic policy fitted in Python. Its model ID is `harbor-paired-v1-52b34a5253e3`. Learned seats in the experimental roster load the [published weights](../../C7/civ3_ai/harbor_policy_learned.json). The standard AI and experimental recovery seats use the handwritten trade policy. Diplomacy and war policies retain their separate weights.

## Current exchange

Across 24 new Python economic positions with venue balances, the deployed model beat the handwritten policy by 28.12 points per position. The paired 95% interval was +14.57 to +42.02. The Rust-fitted challenger scored +2.67, with an interval of −4.64 to +10.37. The same Rust profile and the handwritten policy also played a separate 2,000-game simulator holdout. [Current Python comparison](exchange-policy-check.json) · [Rust holdout](rust-exchange-holdout.json)

## Historical experiments

The results below were measured before the switch to accounts funded by local
sales. The [original Merchant Coast opening](Merchant-Coast-before-market-wallets.c7py)
is preserved alongside those results. The playable opening now has additional
export deposits, and every market account starts at zero. These scores do not
measure policy performance under the new rules.

## Results

Scores measure economic development over 22 harvests. Each comparison uses the same opening, seed and focal civilization for both policies.

| Compared economic policies | Unseen boards | Mean score difference | Paired 95% interval | Higher / equal / lower |
|---|---:|---:|---:|---:|
| Revised handwritten versus pre-audit economy | 64 | +102.8 | +72.9 to +132.7 | 48 / 2 / 14 |
| Learned versus pre-audit economy | 64 | +108.9 | +75.0 to +143.0 | 46 / 2 / 16 |
| Learned versus revised handwritten on initial test | 64 | +6.1 | −14.5 to +23.5 | 26 / 25 / 13 |
| Same frozen policy versus revised handwritten on replication | 192 | +18.5 | +7.9 to +29.9 | 91 / 72 / 29 |
| Both sets combined | 256 | +15.4 | +5.5 to +24.5 | 117 / 97 / 42 |

The initial test was inconclusive on learned versus revised handwritten. We measured the same frozen weights on a further 192 unseen boards without changing the model. The combined improvement was strongest for ordinary trade seats at +24.4 points, with an interval of +16.6 to +32.9. Merchant seats gained an estimated +6.4, with an interval of −11.0 to +22.7. These trials do not establish that the learned merchant strategy is consistently stronger than the revised handwritten one.

On the first 64 boards the learned seat ended with 14.5 more gold than the revised handwritten seat on average. Population growth was similar at +2.02 versus +2.03 citizens. The learned policy leased fewer resources and produced a slightly smaller number of units needing them, 0.23 versus 0.27 per board. For merchant seats on those boards, average realized venue fees rose from 3.97 to 4.97 gold and resale income from 4.22 to 5.72 gold. Mean net cash from debt service was 3.62 gold for both merchant policies. Remaining loans are included separately in the score.

A subsequent [charter-only challenger search](charter-challenge/README.md) screened 53 profiles, selected on fresh boards, and evaluated one rival on 96 further merchant boards. It did not qualify for deployment. Its markets collected less revenue and handled fewer foreign shipments.

## Independent opening from the playable game

We also advanced the shipped **Merchant Coast** position for 22 economic rounds per policy and seat. Each pair began from identical saved bytes with the same handwritten opponents. The selected model was frozen before this opening was measured. One opening can illustrate consequences but cannot measure a campaign win rate.

| Focal state | Learned score | Revised handwritten score | Difference |
|---|---:|---:|---:|
| Rome, chartered merchant | 778.20 | 733.50 | +44.70 |
| China, inland supplier | 262.55 | 218.55 | +44.00 |
| Carthage, harbor customer | 312.95 | 273.95 | +39.00 |
| Korea, cash-poor harbor | 189.40 | 143.10 | +46.30 |

On this opening both Roman policies earned 120 gold from sales, 2 from market fees and 2 from resale markup. Their matched financing produced 8 gold in net debt-service cash. Learned Rome increased its treasury by 468 gold and population by four. Handwritten Rome increased its treasury by 383 and population by five.

A separate [80-harvest infrastructure check](hub-construction.json) removed Carthage's Marketplace, gave it the merchant charter, and cleared its production queue. It used the regular AI tax and citizen-allocation decisions as well as economic rounds. Both governors chose a new market on turn 10 and completed it on turn 38. Neither attracted a foreign shipment there in this position. The handwritten market cleared one domestic food shipment. Building a market alone does not ensure demand, and the 22-turn training trials provide little evidence about long-term construction. Reproduce this check with `python3 scripts/check_harbor_construction.py`.

## What was trained

The model scales six decisions relative to the handwritten value of 100. Higher percentages increase the named preference. A higher reserve holds back more money. Higher markup can lose an order to a competing market.

| Weight | Fitted percent | Affected choice |
|---|---:|---|
| Reserve | 127 | Treasury buffer available for cargo and credit |
| Growth | 90 | Value of food imports for starvation relief or earlier growth |
| Industry | 46 | Willingness to lease a missing resource for production or happiness |
| Credit | 123 | Maximum principal and risk tolerance on paired borrowing and lending |
| Investment | 189 | Priority of markets, harbors and growth improvements in hub cities |
| Markup | 124 | Share of a brokered sale retained by the merchant |

[The trainer](../../scripts/train_harbor_policy.py) evaluated 37 policies on 16 common boards. Candidates included the handwritten policy, single-weight extremes, and 24 stratified samples of all six weights. Six screening leaders and the handwritten policy advanced to 32 fresh selection boards. Only the mean selection score determined the published winner. Those boards are separate from the 64 initial test and 192 replication boards. The paired intervals use 2,000 bootstrap resamples of the per-board differences, with a fixed seed.

[The trial generator](../../scripts/harbor_trials.py) creates established coastal, inland and port cities with the bundled game rules. It varies deposits, roads, sea access, contacts, competing venues, tile yields, treasury, available credit, production queues and stored food. Half of the focal seats hold merchant charters. The remainder are evenly split between the supplier and customer. Some customers incur a one-time treasury shock. Every economic round uses the game’s normal market clearing, payment, growth, mood, treasury, building, and unit production code. Experimental insolvency handling is enabled equally for all comparisons. In current-policy trials only the focal seat changes its trade preferences. The historical comparison changes the entire economy back to the pre-audit implementation, including its counterparties and old pricing.

The objective values changes in liquid gold and outstanding debt, 36 points per additional citizen, 1.4 per stored food, 1.3 per completed unit or building shield and 0.65 per shield in progress. Each additional citizen-turn contributes 0.65, changes in diplomatic standing contribute 0.7 per point and each turn with emergency cuts costs 7. Receivables are discounted by borrower standing and liabilities count in full. Venue fees, resale margins and loan income already change balances and are not rewarded again.

The coefficient choices express a designer’s economic objective. Records of gold, population, unit production, building construction, real sale proceeds, fees, margins, expenses and debt service allow a different interpretation of the results. Military movement, victory, research value and long-run returns on an unfinished harbor are outside this experiment. Market construction was rare in the 22-turn test. The tests verify that investment changes construction priorities, but these data do not establish its long-run payoff.

## Reproduction

A second complete run against the final engine produced the identical training leaderboard, per-seed finalist scores and winning weights. The archived module overlay also reproduced the historical comparator from the original checkout on every board.

Run these commands from the repository with Python 3.13 on Linux. The pre-audit step loads archived source versions of the economic modules used for the historical comparison.

```sh
PYTHONHASHSEED=0 python3 scripts/train_harbor_policy.py pre-audit --jobs 4
PYTHONHASHSEED=0 python3 scripts/train_harbor_policy.py train --jobs 4
PYTHONHASHSEED=0 python3 scripts/train_harbor_policy.py evaluate --jobs 4
PYTHONHASHSEED=0 python3 scripts/train_harbor_policy.py replicate --jobs 4
PYTHONHASHSEED=0 python3 scripts/check_harbor_transfer.py
PYTHONPATH=C7:tests python3 -m unittest test_harbor_trials test_harbor_policy
```

[Training and selection](training.json), [initial test and per-board outcomes](heldout.json), [replication](replication.json), [historical comparator](pre-audit.json), and [fixed-map transfer with opening balances](merchant-coast.json) contain the detailed results.
