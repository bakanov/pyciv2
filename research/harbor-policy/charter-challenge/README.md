# Chartered merchant challenger

This follow-up asks whether a separate merchant profile earns its place alongside the general learned trade policy. Every focal civilization is chartered. All competitors use the revised handwritten policy, and every comparison uses the same worlds and seeds. The economic score and 22-harvest horizon are unchanged.

## Outcome

**Keep the deployed policy.** No finalist passed both the score and business requirements on the selection boards. The highest-scoring rival, a handwritten profile with growth appetite reduced to 45%, went to the two untouched panels as a diagnostic only.

| Mean challenger score change | First 48 | Second 48 | All 96 | Combined paired 95% interval |
|---|---:|---:|---:|---:|
| Versus deployed learned | +12.0 | +35.4 | +23.7 | −5.2 to +53.2 |
| Versus revised handwritten | +24.8 | +39.2 | +32.0 | +9.5 to +55.8 |

The challenger scored above the deployed policy 44 times, tied twice and scored below it 50 times. Across the 96 boards, its venues earned 780 gold in fees and resale markup, compared with 1,194 for the deployed model. It cleared 238 foreign shipments against 381 and arranged 27 financings against 33. Those results fail the venue-income and foreign-activity requirements. They also leave uncertainty about the sign of the score advantage against the deployed model. See [finalist selection](selection.json) and [blind test results](test.json).

## Protocol

The [registered protocol](protocol.json) fixes every candidate, seed and gate before screening. No board from the earlier training or evaluation is reused. The search compares the original 37 profiles and 16 additional profiles varying reserves, production demand, growth, markup, credit and hub investment.

1. Screen all profiles on 16 merchant boards and retain the eight highest-scoring challengers.
2. Select among those eight on 32 different merchant boards, alongside the deployed learned and handwritten profiles. A candidate needs at least an eight-point mean advantage over each baseline and must retain the merchant business described below.
3. Freeze one profile before opening two independent panels of 48 boards each. If none qualified during selection, evaluate the leading rival for information and keep production unchanged.
4. To qualify on the blind boards, the challenger must improve the mean against both baselines in both panels. Across all 96 boards, it needs at least eight points over each baseline with both paired 95% bootstrap lower bounds above zero.
5. The challenger must keep at least 85% of the deployed profile’s foreign clearings, 85% of its actual market fees plus resale income, and 75% of its financings in aggregate. Gross trading activity alone cannot win the search.

The script only writes research records. It never replaces a game model. To replay the registered protocol from the project directory, run the following command.

```sh
PYTHONHASHSEED=0 python3 scripts/train_charter_challenger.py run --jobs 6
```
