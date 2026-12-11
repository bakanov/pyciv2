# Harbor trade in OpenCiv3

The Exchange runs in the Python gameplay engine through the shared Godot renderer.
**Play Merchant Coast** selects that engine from the main menu. The compiled
Rust game uses the standard economy and shares the same map and city screens.
The [player guide](HARBOR_PLAYER_AUDIT.md) walks through a complete sale and
purchase with either a foreign supplier or visiting merchants.

## How a trade clears

1. A supplier starts by listing surplus goods at a reachable home market. Buyers start there too. After five unmatched turns the order can move to a larger merchant market. A city without a reachable home market can approach a merchant market immediately. City size determines capacity, and a merchant charter adds four points for facilities serving foreign traders.
2. The seller's minimum gross price covers transport to the market, handling, corruption, the foreign listing fee and the seller's commission. The buyer's delivered price adds its own commission and freight to the first owned land route or port. Both traders can see the gross ask, net proceeds and delivered price.
3. Foreign parties in a chartered market pay 0.25, 0.50 or 0.75 gold per active turn. The reserve target is 12 gold plus 4 per city and three times any projected one-turn treasury deficit after debt payments. New agreements charge 0.50 below that reserve and 0.75 below half the reserve. The operator's own trades at its own market waive its side's costs. Ordinary domestic markets still charge for freight, handling and corruption.
4. Resource agreements reserve a real spare deposit for 20 harvests. The commission for the term is included in the quote, reserved at closing and earned by the operator's national treasury each active turn. Fractions accumulate toward a spendable gold piece. A broken route, lost deposit or closed market releases the unused commission back to the original trading accounts.
5. Food arrives before growth. A standing food agreement or a booked peer supply agreement can deliver at the agreed price through its 20-turn term. Each delivery needs a viable route, enough surplus, demand and trading gold. Spot lots from visiting merchants or warehouses settle once. An abstract food shipment requires a harbor and market in the receiving city.
6. A trading balance is specific to one civilization at one venue. Sales and borrowed funds can open the account. A loan from a charter holder credits a named market account. The principal and sale proceeds can buy goods at that venue. Loan installments are paid from national treasuries.
7. Only charter holders can buy transferable goods from a third market for their own warehouse. They pay the source market's asking price and freight all the way to their market. Resource stock reserves a real deposit for up to five turns awaiting resale. When resold, it backs a full 20-turn agreement. Warehoused food leaves the supplier's granary at purchase. The merchant can fill a buyer's order directly using a profitable wholesale source.

The calculator lives in `C7/openciv3/trade_calculator.py`. The standing order
book clears bids at harvest using delivered price and listing priority. The
commission ledger tracks treasury accruals separately from fees collected in
each local wallet. The warehouse buys and sells through those same venue
accounts. Review the [player guide](HARBOR_PLAYER_AUDIT.md) for the controls.

## Roads and harbors

Each land leg can use the carrier's territory, neutral land, and the countries
at its two ends. A third country's territory requires an active Right of
Passage or directional access grant for that carrier. Expiry, war, or a trade
embargo can interrupt the route. A shipment can use up to two passable
off-road steps per leg at 2 gold per step, four times the ordinary road rate.
The Exchange shows off-road steps in the freight breakdown.

After Construction, workers can lay cobblestone directly or pave an ordinary
road. A linked paved stretch costs half the movement of a regular road and
one third less land freight per step. Ordinary road yields and connections
still apply. Paving takes half again as much work as a regular road. Once a
worker's owner knows Steam Power and the tile has access to the required
resources, **Build Railroad** upgrades either surface. The connection stays
open during construction and keeps the paved freight rate as a railroad.

A merchant charter and Monarchy unlock the Trade Harbor in coastal cities.
It costs 50% more shields at the base rate and replaces a regular Harbor when
built. It retains water trade, coastal food and veteran ship production.
It reverts to a regular Harbor if the city changes hands to a civilization
without a merchant charter.
A voyage using a Trade Harbor at either end pays half the distance charge
for its sea leg. Port handling and shipment terms still apply. Visiting
merchants quote a 25% premium when goods enter at a Trade Harbor. The usual
premium is 50%. At the same market, a strategic import costs at least one
gold more than the cheapest delivery from another civilization.

## Recruiting advanced units

Open **Recruit units** in the Harbor Exchange and choose an open harbor
connected to one of your designated markets. Merchant civilizations can pay
treasury gold to hire Veteran and Elite units from independent merchants.
Rulesets with renamed ranks use the first two promotions above ordinary
city training.
The recruit arrives at full health and can move the following turn. Foreign
unit types are available, and the seller provides the equipment. The purchase
leaves the city's production queue and population intact.

The Exchange identifies unique units by civilization. In Merchant Coast, Rome
can recruit Japan's Samurai even when Japan is absent from the map. Japan
retains the right to train Samurai through ordinary city production. The
portable roster also includes the Rider, Keshik, Swiss Mercenary, and Carrack
with bundled sprites.

An unknown unit unlock in the current or next era qualifies when any branch
of the technology tree or complete research plan reaches it in three to seven
unlearned advances, including the unlock itself. Branches can cross into the
next era through a required advance that could finish the current era. The
Exchange displays the shortest qualifying distance and recalculates offers as
you research.

The base price uses the unit's shield cost at the ruleset's cash hurry rate.
Independent merchants add a 50% premium at a regular harbor or 25% at a Trade
Harbor. The Veteran and Elite fees add about 25% and 50% of the base price,
respectively, rounded up to whole gold. The Exchange shows the full price
before you buy.

## Starting positions and opponents

New campaigns assign one merchant charter per eight active civilizations,
with a minimum of one. The human player holds the first charter. The world
seed determines which AI civilizations receive any additional charters.

**Play Merchant Coast** loads [the playable opening](scenarios/Merchant-Coast.c7py).
It can be rebuilt with `(cd C7 && python3 -m civ3_console.merchant_coast ../scenarios/Merchant-Coast.c7py)`.
Deposits at each of the four civilizations give the starter a broad trade
catalog without revealing later technologies. On other maps, available goods
follow the ruleset, research, cities, routes and actual supplies.

The Trade advisor compares reachable delivered quotes when an import can unlock
production or bring a city to its growth threshold sooner. A recommendation
shows the supplier, venue, price and receiving city. Open the recommended offer
to review the current quote and confirm the purchase using that market's gold.

After founding five cities, a civilization's settlers found villages. Starting
cities count toward the founding limit. Villages grow to three residents and
produce food and gold. Their commerce goes to taxes, and Wealth earns one gold
in standard games. A merchant civilization can sell village food through a
reachable market, including inland villages linked by road.

The default launcher uses a mix of learned and handwritten opponents. Use
`scripts/run-merchant.sh --standard-ai` for standard opponents. Rival buyers
fund purchases from their local venue accounts. The bundled Python-fitted
policy scored higher than handwritten play on 24 fresh Python economic
positions. The Rust-fitted policy's results on those positions were comparable
to handwritten play. The comparison includes venue gold in the economic score.
[Python comparison](research/harbor-policy/exchange-policy-check.json)

The [policy research](research/harbor-policy/README.md) links the current
comparison and the original training runs.

## Running the checks

From the experiment directory, run the focused Python and Godot checks.

```bash
PYTHONPATH=C7:tests python3 -m unittest discover -s tests -p 'test_harbor*.py'
PYTHONPATH=C7:tests python3 -m unittest test_merchant_coast test_trade_infrastructure
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_standing_smoke.gd
scripts/run-merchant.sh --standard-ai --headless --script res://Tests/shared_harbor_recommendations_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_warehouse_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_coast_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_controls_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_shop_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_shop_layout_smoke.gd
scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_shop_gallery_smoke.gd
```

Run the complete Python campaign checks from the game repository. The
verification uses the normal movement and economic turn controller, including
save and reload at each campaign's midpoint.

```bash
python3 scripts/verify_harbor_campaigns.py --output build/harbor-verification.json
```

| Campaign | Turns | Opponents | Shipments |
| --- | ---: | --- | ---: |
| Merchant Coast | 72 | Handwritten | 130 |
| Merchant Coast | 72 | Fitted and handwritten | 135 |
| Generated continents | 170 | Fitted and handwritten | 127 |

All three finished with time-limit victories and resumed from their midgame
saves. [Verification results](research/harbor-policy/main-integration-verification.json)

For the independent single-harbor fixture, also run the following.

```bash
mkdir -p build
(cd C7 && PYTHONPATH=. python3 Tests/make_harbor_fixture.py ../build/Harbor-Exchange-Demo.c7py)
OPENCIV3_TEST_HARBOR_SAVE="$PWD/build/Harbor-Exchange-Demo.c7py" scripts/run-merchant.sh --headless --script res://Tests/shared_harbor_exchange_smoke.gd
```
