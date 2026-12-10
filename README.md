# OpenCiv3

OpenCiv3 is an open-source, mod-oriented reimagining of _Civilization III_, built
with typed Python and Godot. It includes a graphical game and a complete text
console frontend for playing and testing without graphics.

**Status:** pre-alpha. Core turns, cities, units, research, diplomacy, AI,
combat, saves, and several victory conditions work, but the game is not yet a
complete replacement for Civilization III.

OpenCiv3 is not affiliated with Firaxis Games, BreakAway Games, Hasbro,
Infogrames, Atari, or Take-Two Interactive. Civilization is a trademark of its
respective owners.

## Requirements

- Linux x86-64
- Python 3.13 or newer for tools and console tests
- Standard Godot 4.7.2 for the graphical frontend; no .NET/Mono version
- A Civilization III Conquests or Complete installation for the graphical game

Commercial Civilization III files are **not included** and must stay outside the
repository. See [asset configuration](doc/assets.md).

## Clone

```bash
git clone <repository-url> OpenCiv3
cd OpenCiv3
```

## Run in the console

The console needs no Godot installation, py4godot binding, or third-party Python
packages.

```bash
python3 -m venv .venv
export CIV3_HOME="/path/to/Civilization III"
.venv/bin/python scripts/console_game.py \
  --scenario "$CIV3_HOME/Conquests/Scenarios/2 MP Rise of Rome.biq" \
  --rules "$CIV3_HOME/Conquests/conquests.biq" \
  --civilization Rome --difficulty Monarch
```

Enter `help` for map, unit, city, research, combat, government, victory, and save
commands. Load an existing native save instead with:

```bash
.venv/bin/python scripts/console_game.py --load game.c7py
```

Run an unattended campaign or a reproducible command script:

```bash
.venv/bin/python scripts/console_game.py --load game.c7py --auto 25 --batch
.venv/bin/python scripts/console_game.py --load game.c7py --script campaign.txt --batch
```

See [console commands](C7/civ3_console/README.md) and
[console gameplay testing](doc/console-testing.md).

## Run the graphical game

Install the pinned standard Godot release and build the native extension with
Cargo and an interpreter that can import the current py2rust checkout. Set
`CIV3_HOME` to your Civilization III installation. [Asset configuration](doc/assets.md)

```bash
python3 scripts/setup_godot.py
export CIV3_HOME="/path/to/Civilization III"
PY2RUST_PYTHON=/path/to/py2rust-env/bin/python python3 scripts/build-native.py
scripts/run-godot.sh
```

The build stages a separate Godot project in `build/native-stages/` and points
`build/native` to it after Cargo and Godot import succeed. Pass `--offline` to
the build script when the Cargo dependencies are cached. Set `OPENCIV3_STAGE_DIR`
to stage builds on another disk. The default launcher
and the Python reference launcher use the same staged scenes and Rust
extension. To run the Python gameplay engine behind that renderer, run:

```bash
scripts/run-reference.sh
```

The native launcher runs without Python. The reference launcher starts a Python
3.13 gameplay subprocess. Set `OPENCIV3_REFERENCE_PYTHON` to choose its interpreter.
Set `GODOT_BIN` to use a Godot executable outside `.tools/godot`.

### Automatic city production

When one of your cities needs a new project, it prefers science buildings,
then culture, food and growth, trade and commerce, happiness, and other
buildings. It trains a worker only when all your current workers are working
and your workers plus queued workers are below 1.5 per city or village. When
it chooses a military unit, it takes the eligible unit with the highest shield
cost. Settlers and capital relocations are manual orders. A city falls back to
Wealth when no project qualifies and the rules allow it.

### Harbor Exchange

New Python campaigns include city markets, venue accounts, merchant charters,
and trade advice. Start the guided opening from **Play Merchant Coast**, or
launch the Python game with experimental opponents.

```bash
scripts/run-merchant.sh
```

Open **Exchange** from the map toolbar or press **Ctrl+T**. In Ostia, sell a
surplus Wines lease to fund the local account. You can compare delivered Iron
prices, place bids or offers in your own market, arrange food deliveries, and
follow orders in the trade advisor. Charter holders also have access to credit
and warehouse resale. New campaigns reserve the first merchant charter for you.
One in eight participating civilizations receives a charter, rounded down with
a minimum of one.

Construction unlocks Cobblestone Roads. Workers can turn them into railroads
with Steam Power and the required resources. Land freight needs active Right
of Passage across third-party territory and can use up to two off-road steps
per leg. Monarchy unlocks the Trade Harbor for charter holders.

The merchant launcher mixes fitted and handwritten trade policies. Use
`scripts/run-merchant.sh --standard-ai` for handwritten opponents.
[Player guide](HARBOR_PLAYER_AUDIT.md) · [Trade rules](HARBOR_TRADE.md) ·
[Policy evaluation](research/harbor-policy/README.md)

### Experimental AI

At launch, choose **Yes** to use the experimental diplomacy agents and rules
with the same graphical frontend. Choose **No** for the standard game. The
experimental mode uses Python 3.13 or newer. For a scripted launch, pass
`--experimental-ai` or `--standard-ai` after `--`.

Open **Preferences** and use **AI aggressiveness** to choose **Less aggressive**,
**Balanced**, or **More aggressive**. Balanced keeps the calibrated war pace.
The other presets adjust the roll that rivals use to start an eligible war by 12%
in either direction, and slightly shift how much ongoing wars deter new ones.
The main-menu choice is the default for new campaigns. Change the current
campaign from **Game Menu → Preferences** during your turn. Its choice is stored
with its save.

Experimental AI uses a ranked mix of learned policies and four handwritten
strategies. The highest-ranked policy gets a guaranteed seat and the largest
share of the other seats. The game seed determines the assignments. The learned
roster includes finalists from gradient and mutation training, with their
military spending targets and offensive biases. By default the AI
follows the full-rule Rust simulator's direct decision process. It
scores eligible wars and treaty offers, checks the receiving AI's willingness
to accept, and takes the best approved action. Treaties win ties with war. The
policy waits when there is no eligible action with a positive score.

With the Rust `war_calculator` executable installed, one fifth of AI
civilizations at setup can forecast war and peace. The roster follows the
campaign seed and rounds down to a whole civilization. Before an equipped AI declares war,
offers peace, or accepts a peace settlement, the worker compares the proposed
action with the current stance. It plays up to 24 turns on the known land front
under three assumptions about enemy reserves. A missing front makes a declaration
forecast inconclusive. The AI uses its usual policy in that case. Both peace
negotiation panels can request a forecast. Autopilot shows the followed
civilization's projected city counts, losses, treasury, and final war status.
Set `OPENCIV3_WAR_FORECASTS=0` to disable these reviews, or give it the path to
a compatible executable. The desktop build supplies `war_calculator` when
`OpenCiv3-Diplomacy-Sim` is a sibling checkout. Installations with an older
compatible `campaign_plan` executable can also use that worker.

The `civ3_ai.war_calculator` module can build a request from a game position and
run it directly through `WarCalculator.run`. From the sibling simulator, build
`war_calculator` with `cargo build --release --locked --bin war_calculator` to
include a real Rust battle in the Python suite. Run the suite from this checkout.

```sh
PYTHONPATH=C7 .venv/bin/python -m unittest discover -s tests -p test_war_calculator.py
```

To opt into STRIPS planning, launch with `OPENCIV3_CAMPAIGN_PLAN=1` to look for
the Rust forecast worker in the game build, the sibling simulator's release
build, or on `PATH`. Set the variable to an executable path to use that worker
directly. With `OPENCIV3_CAMPAIGN_PLAN=1`, `scripts/build-native.py` also builds
the worker if `OpenCiv3-Diplomacy-Sim` is a sibling checkout. Set the variable to
`0` to select direct policy decisions explicitly.

The planner compares current orders with alternatives for expansion, spending,
research, war, and diplomacy, including AI-sponsored wars. The worker forecasts
those candidates from the civilization's view of the map. The game applies the
next step and reviews the plan every four turns or after a change such as a refused
treaty or emergency treasury cuts. A loaded game builds fresh plans from its
current orders.

Every AI civilization starts with the **robust handwritten policy** and
switches to its assigned learned or handwritten policy after 50 completed turns. On turn 100,
up to three of the weakest AI civilizations return to the handwritten policy.
The audit ranks them on settlements, population, territory, production,
research, treasury, debt, local defenses, and unrest. It reviews the standings
every 20 turns. An improved civilization that has held its cities can let a
weaker rival receive the policy. At capacity, the improved civilization
returns to its assigned policy. From turn 100 onward, assignments are capped
at 40% of surviving civilizations, rounded down, and carry over in the save.
Autopilot's followed civilization takes part at every stage. Audit news
respects the viewpoint's contacts.

The robust handwritten policy focuses on garrisons, affordable expansion,
steady research, and a treasury that can cover upkeep and loan payments. It
prepares an escort before committing to a colony and keeps the escort with
the settler through founding. It avoids starting wars and prioritizes
affordable peace while defending its cities. The treasury redirects science
spending before disbanding troops, and emergency cuts start with expendable
units. The campaign planner weighs potential city losses and disbandments.

In **Diplomacy**, open **Treaties & Loans**
to quote a loan, make a pact, recruit a partner for war, request passage, or
negotiate a peace settlement. The quote shows principal, interest, total
repayment, and installments. Peace can include gold and a noncapital city.
The panel shows reputation and any outstanding loan between the two sides.
Open saves made in this mode by choosing **Yes** at launch.

Choose **Autopilot Mode** on the main menu or run
`scripts/run-native.sh -- --autopilot` to watch one civilization on a random
map with its normal fog of war. Experimental AI plays every civilization.
At turn 50, the civilization you follow uses the highest-ranked policy in
the deployment roster. Set `OPENCIV3_AUTOPILOT_POLICY` to a learned ID from
that roster to keep it in use for the followed civilization from turn 50.
Set `OPENCIV3_AUTOPILOT_MAP_SIZE=140x140` to
choose an available map size and run with the usual Autopilot population.
Offers involving the civilization you follow stay on screen for three seconds
before the agreement result appears, and play resumes automatically.

Every game with AI opponents has an aggressive rival. In games with several
opponents, manipulative leaders can recruit neighbors into wars while staying
at peace themselves. Leaders have stable traits that shape how fear, anger,
and trust affect deals and local campaigns. Their moods change over time.
The military advisor reports growing hostility, and the treaty panel shows
the other leader's negotiating stance.

Leaders remember military losses, lost towns, and peace payments against
each opponent. A crushing defeat discourages another campaign for many
turns. A narrow defeat can motivate a vengeful leader once their army and
economy have recovered. These memories carry across Experimental AI saves.

At peace, units need Right of Passage to enter another civilization's
territory. Once you have contact, you can request passage from the Diplomacy
screen at any technology level. The agreement grants access to the named
traveler for the agreed term. Scenario allies can contact each other from the
start of a campaign.

**New Game** uses the rules from your Civilization III installation. Choose
map size, seed, landform, climate, and other world settings, then choose
your civilization, opponents, difficulty, and victory conditions.

New maps default to **Classic Civ III** pacing. The calendar starts in
4000 BC and reaches 1900 AD at turn 415. Funded research uses the Conquests
limits of 4 and 50 turns. **Installed Rules** uses the calendar and research
limits from the installation. Classic pacing starts six civilizations on
an 80 × 80 Autopilot map.

Experimental AI can run a balanced budget while funding Ancient research.
When science income is low it assigns an unlocked scientist if the town
can spare a worker and the empire can cover its budget and loan payments.

**Go To** activates as soon as a movable unit is selected. Point at a tile to
preview the route and left-click to move, including onto a friendly city or
unit stack. Click the selected unit's tile to cycle the stack. Double-click an
owned city to open it. Shift+left-click issues a city move immediately.
Right-click or press **Esc** to cancel the preview. Use **Alt+right-click** to
inspect terrain.

A military unit that takes an enemy city captures it and its residents.
City abandonment is disabled.

Each side of a trade can offer one technology along with gold or resources.
For ordinary two-sided exchanges, the higher valuation can be at most 50%
above the lower one. When pricing goods, the game subtracts gold returned to
the payer, including recurring payments over the deal's duration. Gifts,
peace terms, passage agreements and embargoes have separate diplomatic value
and are exempt from the commercial balance limit.

City governors automatically reassign citizens to prevent riots while protecting
each city's food supply. The Domestic Advisor asks for help when the available
city assignments cannot prevent disorder. Empire spending stays at the rates
you set in **Economy**.

### Saves and media

Both launchers open campaigns at the capital with the default zoom. A campaign
without a city opens at the starting settler. The opening camera position is
independent of which unit the checkpoint restores as selected.

Use **Save Game** (Ctrl+S) to name a file and **Load Game** (Ctrl+L) to reopen
it. Both modes can open Python gameplay saves (`.c7py`). The Rust mode
also opens and writes its replay checkpoints (`.c7native`). The Python
reference mode writes `.c7py` saves. Both modes honor the
[save-folder setting](doc/assets.md#save-location).

When Rust mode resumes a Python save, its new checkpoints and autosaves
include the starting snapshot. You can reopen those checkpoints after moving
the original `.c7py` file.

Open **Preferences** (Ctrl+P) to set audio levels, choose how many recent
autosaves to keep, and control ordinary research prompts. Autosaves keep the
initial turn separately and rotate recent saves within each campaign.

Open **Map Options** from the map toolbar or Game Menu to control the grid,
zoom, unit animations, and undiscovered resource indicators. Ctrl+G toggles
the grid, Z switches between 50% and 100% zoom, and H centers on your capital.

Open **Diplomacy** and choose **Negotiate Trade** to exchange gold, technologies,
and resources or propose a treaty. Each side can include one technology per
deal. The game rejects severely unbalanced exchanges. **Suggest Terms** prices
the exchange.
Incoming offers use the same screen and can be accepted, declined, or edited
into a counteroffer.

To convert a save from the command line:

```bash
PYTHONPATH=C7 .venv/bin/python scripts/import-legacy-save.py \
  input.sav "$CIV3_HOME/Conquests/conquests.biq" dev.c7py
```

Native saves can move between the console and graphical frontends.

## Development and verification

Install the type-checking dependency and run the suite:

```bash
.venv/bin/pip install -r requirements-dev.txt
PYTHONPATH=C7 .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m mypy
```

Run shared renderer smoke tests after building the native project:

```bash
scripts/run-native.sh --headless --script res://Tests/shared_renderer_smoke.gd
scripts/run-reference.sh --headless --script res://Tests/shared_renderer_smoke.gd
```

To compare map draw commands, minimap state, city map and management data,
and HUD text from the two game engines, run:

```bash
python3 scripts/check-render-parity.py
```

The check compares opening, panning and zooming, and the state after each of
two turns. Use `--turns 0` to compare a shared save without advancing it.
Pass `--work-plot` to add a checkpoint after removing a worker from
the selected city's first worked plot. Pass
`--save /path/to/campaign.c7py --city 0` to compare a campaign imported into
both modes. The command reports the first differing field in each view.
The test turns decline trade offers and use isolated temporary settings.
Pass `--output-dir /path/to/captures` to retain each mode's JSON capture and
Godot log.

For the authored scenario test, set `OPENCIV3_TEST_BIQ` to your
`2 MP Rise of Rome.biq` file and run `res://Tests/shared_scenario_smoke.gd`
with either launcher.

Asset-dependent Python tests use `CIV3_HOME` or `OPENCIV3_TEST_MEDIA` and skip
when media is unavailable. Godot smoke tests use `CIV3_HOME` or the settings in
`C7/C7.ini`. Godot currently reports texture and resource leaks during shutdown.

## Project layout

- `C7/strategy` — reusable game-independent algorithms and contracts
- `C7/civ` — reusable civilization-family interfaces and values
- `C7/openciv3` — Civ3 rules, game logic, models, importers, and persistence
- `C7/civ3_ai` — documented, replaceable nonhuman decision engine
- `C7/civ3_console` — Godot-free text frontend
- `tests` — Python regression and console campaign tests
- `doc` — architecture, assets, build, and testing documentation
- `scripts` — setup, launch, conversion, and export tools

Read [architecture](doc/architecture.md) for package boundaries and
[Linux export instructions](doc/build.md) for distributable builds.

## License and contributing

Source code is available under the [MIT License](LICENSE). Third-party notices
are in [NOTICE.md](NOTICE.md). Commercial Civilization III assets have separate
licenses and are not part of this repository.

Project links: [OpenCiv3.org](https://www.openciv3.org) ·
[CivFanatics](https://forums.civfanatics.com/forums/civ3-future-development.604/) ·
[Discord](https://discord.gg/uwxUuWhM89)
