# Trading at a city market

Run `scripts/run-merchant.sh` in this checkout and choose **Play Merchant Coast**.
Open **Exchange** on the map toolbar or press **Ctrl+T**. You can also enter from
a harbor city's food controls. The game waits for you to confirm each trade.

## Buy a lease in Ostia

1. Choose **Ostia** as the market and receiving city. The market balance starts at zero. Select **Wines** in **Your inventory** and confirm the sale of one surplus deposit. You keep the other.
2. Select **Iron** from China. The details show how much China receives and the total you pay. The 20-turn lease lets Ostia train swordsmen while the route stays open.
3. To buy premium iron from visiting merchants, sell **Wines and Furs** first, then choose the premium offer. The catalog lets you compare the alternatives before confirming.
4. Visit **Luoyang** to see a separate balance. Sales and loans at a venue leave gold available for trade there.

## Place a bid or offer

Open **Exchange → Market orders** and choose a market. Select **Buy** or **Sell**,
a city and a good. Enter a maximum delivered bid or a minimum gross sale price.
The gross price covers the seller's transport, handling, corruption, listing
fee and commission. The buyer pays its own commission and freight. When you
buy or sell at your own chartered market, your side pays zero overhead.

The freight breakdown identifies steps without roads. A land leg can use up to
two at 2 gold each. If a land route crosses another country's territory on the
way to its trading partner, the carrier needs that country's active Right of
Passage. When a grant expires, only routes with another viable path stay open.

You can cancel an open listing to release the goods or held gold. After five
unmatched turns, a local listing can move to a larger chartered market. A bid
needs funds at that market to clear. A foreign open sale can pay up to 2 gold
per turn in listing fees, and a foreign bid can pay 1. The order book shows
actual local fees and earned treasury commission.

**Trade advice** on the map announces arrivals and matches. Select a dispatch
for prices, proceeds and a link to the order book. Resources lease for 20
turns. Food agreements can deliver on successive harvests while the route,
supply, demand and gold qualify. Cancel a pending food delivery in the Ledger.

## Fund customers and stock a warehouse

Open **Credit** to borrow at a specific merchant market. If you hold the
charter, you can fund a customer from your treasury or borrow from one trader
and on-lend at a margin. The customer uses the principal for goods at the
chosen market and repays installments from its treasury.

In a tested Merchant Coast opening, Rome funded Carthage's account at Ostia.
Carthage and China both moved their listings there after five turns at home.
China asked for 28 gold and kept 16 after paying freight, handling, the
listing fee and its share of commission. Carthage paid 36 gold including
its own commission and the freight to its border. Rome's treasury accrued
0.5 gold per active turn from both shares. The terms hold for the 20-turn
agreement even if Rome raises the price of new business.

![Trade advisor showing Carthage buying Iron from China at Ostia](doc/harbor/market-agreements-advisor.jpg)

A charter holder can sell goods at Luoyang, then use **Exchange → Warehouse**
to buy Iron from Luoyang for stock at Ostia. The upstream price includes
the trip to Ostia. The stock can clear a foreign bid or sell in the catalog.
To source a match at the next harvest, select a funded foreign bid in **Market
orders** and choose **Authorize resale** when an eligible source is available.

## Verification

The [implementation guide](HARBOR_TRADE.md) lists the Python tests and Godot
walkthroughs for market routing, credit, supplier and customer prices,
commission accrual, warehouse purchases, and save and load.

The Harbor Exchange tests and the Godot standing-order and warehouse
walkthroughs pass in the main game. The Python suite ran 1,024 tests with 22
optional cases skipped. Three complete Python campaigns went through midgame
save and reload. With original Civ III media enabled, the Monarch treasury
test reports a one-gold discrepancy in each of its two cases. Both
discrepancies also reproduce on the original main branch.
[Campaign results](research/harbor-policy/main-integration-verification.json)
