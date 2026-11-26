# Console gameplay testing

The console is a second frontend over the complete game engine, not a simplified
simulation. It can load the same native saves as Godot and invokes the same human
commands, rules transitions, AI decisions, combat, and victory checks.

## Automated suites

Run from the repository root:

```sh
PYTHONPATH=C7 .venv/bin/python -m unittest discover -s tests -p 'test_console*.py'
PYTHONPATH=C7 .venv/bin/python -m unittest discover -s tests -q
PYTHONPATH=C7 .venv/bin/python -m mypy
```

The campaign suite verifies direct combat and promotion output, city production,
settler founding, worker jobs, multiple autoplay rounds, batch command files,
save restoration, and a declared conquest victory. The broader suite separately
covers movement legality, bombardment, transport, economy, diplomacy, government,
AI heuristics, and every implemented victory rule.

## Interactive coverage

Start a scenario with `scripts/console_game.py`, then use `help`. The command set
supports:

- selection, movement, direct attacks, bombardment, air rebasing, fortification,
  exploration, automation, upgrades, pillaging, joining, disbanding, and carriers;
- city founding, worker jobs, production choices, and hurrying;
- research, spending, revolutions, government selection, and war declarations;
- native saves, victory status, and spaceship launch.

Unknown names and stale commands are rejected by the normal controllers. Combat
uses real movement entry rules, including war confirmation. The text map honors
known and visible information rather than exposing the full world.

## Unattended campaigns

`auto N` delegates the active human phase to `CivilizationAI` through an explicit
`automated_human` option. Normal human/AI guards remain unchanged. Automation
includes strategic priorities, research, trade, production, settlers, escorts,
workers, defense, combat, spending, and the economic round.

Use `--auto N --batch` for a single policy run or `--script FILE --batch` for a
reproducible command sequence. Save at the end and reload to verify persistence.
Stop conditions include turn count, victory, and observer-mode defeat.

## Real-asset campaign checklist

A meaningful graphical-free acceptance run should verify:

1. Scenario and rules import, initial human turn, and fog-limited text map.
2. Research selection and completion, treasury changes, and production choices.
3. Settlers founding cities and escorts accompanying them during peace and war.
4. Worker improvements and persistent AI plans.
5. War declaration, combat, unit removal, promotions, and city capture/destruction.
6. Multiple economic rounds without invalid state or duplicated phase completion.
7. Native save/load in the console and compatibility with the Godot frontend.
8. A declared victory and its correct winner/kind in `victory` output.

The Rise of Rome campaign in this checkout reached turn 25, including war,
combat, trade offers, discoveries, production, and expansion. It exposed a
wartime escort-recruitment bug that left settlers waiting indefinitely. The
regression test now requires escort recruitment during war, and the resumed save
successfully founded Aquileia after the fix.

## Scope

Automated tests do not prove that every possible modded ruleset is balanced or
that every campaign will reach a particular victory quickly. They verify that
the complete mechanics are accessible and operate without graphics. Long campaign
runtime grows with unit count; use small fixtures for fast regression tests and
real scenarios for acceptance campaigns.
