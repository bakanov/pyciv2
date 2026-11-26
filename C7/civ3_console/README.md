# OpenCiv3 console

A text-only frontend for the same engine used by the Godot game. It imports no
renderer, scene, audio, or py4godot module. Commands call the same turn-guarded
human controllers and consume the same typed events as the graphical frontend.

## Start a scenario

```sh
PYTHONPATH=C7 python3 -m civ3_console \
  --scenario "/path/to/Conquests/Scenarios/2 MP Rise of Rome.biq" \
  --rules "/path/to/Conquests/conquests.biq" \
  --civilization Rome --difficulty Monarch
```

The rules path defaults to the scenario path. Civilization and difficulty default
to the first playable entries. To resume a native save instead:

```sh
PYTHONPATH=C7 python3 -m civ3_console --load game.c7py
```

## Commands

- `status`, `map [X Y]`, `units`, `cities`, `victory`, and `plans` inspect state.
- `select ID`, `move X Y`, `attack X Y`, `bombard X Y`, `fortify`, and `skip`
  control movement and combat. Attacks report combat outcomes and promotions.
- `found [NAME]`, `work [NAME]`, `explore`, `automate`, `upgrade`, `pillage`,
  `join`, `disband`, `transport [ID]`, and `rebase X Y` cover unit missions.
- `produce CITY [NAME]` lists or changes production; `hurry CITY` revalidates and
  pays the current hurry quote.
- `research [NAME]`, `economy [SCI LUX]`, `government [NAME]`, and `revolution`
  manage research, spending, and government.
- `war CIVILIZATION` declares war. `launch` launches a completed spaceship.
- `end` completes one human phase; `auto [TURNS]` uses the full normal AI policy
  for the human player for 1–10000 turns, including strategy, research, trade,
  production, workers, settlers, defense, and combat.
- `save PATH` writes a normal compressed OpenCiv3 save during a human turn.
- `help` and `quit` provide help and exit.

AI trade offers are reported and declined during manually controlled turns.
Autoplay can negotiate among automated civilizations without a graphics prompt.
The ASCII map only displays information available to the human player.

`ConsoleSession.execute` returns command output as text, allowing scripted tests,
alternative terminal UI toolkits, chat adapters, or remote frontends without
terminal scraping.

## Reproducible campaigns

Autoplay directly from the command line and exit without reading stdin:

```sh
.venv/bin/python scripts/console_game.py --load game.c7py --auto 25 --batch
```

For a reproducible sequence, put one command per line in `campaign.txt`:

```text
war Egypt
auto 25
victory
save after-war.c7py
```

Then run:

```sh
.venv/bin/python scripts/console_game.py --load game.c7py \
  --script campaign.txt --batch
```

The same commands work interactively. `auto` stops early at victory or defeat.
Output reports completed turns, unit phases, human battles, discoveries, trade
offers, and the winner. Native saves can be resumed in either console or Godot.

## Testing layers

- `tests/test_console.py` covers inspection, research, turns, and save restore.
- `tests/test_console_campaign.py` covers direct combat, production, founding,
  worker jobs, multi-turn autoplay, batch execution, and conquest victory.
- Real-asset campaigns exercise scenario import, map knowledge, AI planning,
  economy, research, diplomacy, combat, expansion, and save compatibility over
  many turns without initializing graphics.

See `doc/console-testing.md` for the campaign procedure and verification scope.
