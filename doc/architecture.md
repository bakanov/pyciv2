# Architecture

OpenCiv3 is organized around dependency direction, not around a renderer. Each
package has its own README and public contracts.

```text
strategy                 Generic algorithms and turn/random contracts
   ↑
civ                      Civ-family values, structural models, and queries
   ↑
openciv3 rules + logic   Civ3 data, rules, state transitions, and persistence
   ↑
civ3_ai                  Nonhuman decisions expressed through rules commands
   ↑
civ3_console  Godot UI   Replaceable presentation frontends
```

The diagram shows allowed conceptual dependencies. `civ3_console` and the Godot
code are siblings, not layers on top of one another. Neither reusable package
imports a concrete game, AI, frontend, py4godot, or Godot.

## Packages

### `C7/strategy`

Game-independent grid algorithms, seeded random sequences, noise, height maps,
and minimal event/random protocols. Use this package for another turn-based
strategy game without importing OpenCiv3. See `C7/strategy/README.md`.

### `C7/civ`

Civilization-family contracts for maps, cities, units, resources, work orders,
and yields. Protocols are structural: game models conform without inheritance.
Shared queries do not encode a particular ruleset. See `C7/civ/README.md`.

### `C7/openciv3`

The concrete Civ3 realization. It contains:

- **Rules and state:** `rules.py`, `unit_rules.py`, `building_rules.py`,
  `government_rules.py`, `global_rules.py`, `scenario_model.py`, `world.py`,
  `cities.py`, `units.py`, and `players.py`.
- **Game logic:** movement, combat, production, research, economy, diplomacy,
  visibility, work, lifecycle, and turn sequencing. Rules functions are the only
  authority for whether an action is legal and how its state transition works.
- **Adapters:** BIQ/SAV/JSON importers and versioned native persistence. Binary
  formats and media catalogs do not belong in reusable packages.
- **Human command controllers:** `HumanUnits`, `HumanCities`, `HumanResearch`,
  and related classes guard commands by active player and turn.

### `C7/civ3_ai`

The nonhuman decision implementation. It reads game state and invokes ordinary
rules commands; it does not duplicate rules or receive privileged hidden-map
access. `TurnDecisionEngine` is the replacement interface. Its README is the
primary guide to decision order, plan persistence, scoring, information limits,
and cancellation behavior.

### Frontends

`civ3_console` and the Godot scenes consume the same controllers and turn events.
They format output and collect input but do not simulate gameplay independently.
A frontend can be replaced without changing rules or AI. A native `.c7py` save
can move between them.

## Dependency rules for new code

1. Do not import `openciv3`, `civ3_ai`, a frontend, or py4godot from `strategy`
   or `civ`.
2. Put reusable algorithms below game-specific models; use protocols or generic
   type variables instead of importing a concrete entity.
3. Keep rules data and legal state transitions in `openciv3`, not in AI or UI.
4. AI chooses among legal actions. It must not implement a second version of
   movement, combat, economy, visibility, or production rules.
5. Frontends may render events and call human command controllers. They must not
   mutate entity fields to bypass those commands.
6. Use injected seeded randomness for deterministic decisions and generation.

## Console

Run a scenario or save through `scripts/console_game.py`. The console supports
text-map and state inspection, unit and city commands, research, combat,
AI-plan inspection, complete turn processing, multi-turn autoplay, victory, and
native save/load. See `C7/civ3_console/README.md` for commands and
`doc/console-testing.md` for campaign verification.

## Verification

- The Python suite tests rules, AI decisions, reusable-package dependency
  boundaries, console commands, and native save restoration.
- Console smoke testing uses real scenario data and performs movement, research,
  a full AI round, and save/load without initializing Godot.
- Graphical smoke tests continue to verify the sibling Godot frontend.
