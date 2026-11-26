# Civ

An independent foundation for civilization-style turn-based strategy games.
It describes common concepts without selecting a particular ruleset, historical
setting, technology tree, combat system, user interface, or rendering engine.

## Contracts

`civ.interfaces` contains structural protocols. Implementations do not inherit
from these protocols; they only need to expose the documented attributes.

- `Game`, `RuleSet`, and `Player`: the read-only view needed by shared queries.
- `GridMap` and `Tile`: map dimensions, wrapping, coordinates, and resource IDs.
- `City`: identity, ownership, name, location, and population size.
- `Unit`: identity, ownership, location, movement, and current work assignment.
- `Resource`: name, discovery prerequisite, and tile-yield bonus.
- `WorkOrder`: duration, resource requirements, command name, and animation.

A realization may add any additional state and behavior. Persistence, binary
formats, scenario scripting, media, and platform APIs intentionally remain
outside this package.

## Shared values and queries

- `civ.economy.Yield`: food, production, and commerce as an immutable value.
- `city_at` and `units_at`: location-based entity lookup.
- `idle_workers`: units eligible for a new assignment before ruleset-specific
  validation.
- `work_area`: near-to-far candidate tiles around a settlement.
- `visible_resource`: prerequisite-based resource discovery.

These operations contain no rendering, file I/O, global state, or game-specific
rules. A text frontend and a graphical frontend should call the same realization
of these contracts and receive the same results.

## Dependency rule

This package may depend on `strategy`, but never on a concrete game, an AI
implementation, or a frontend. Rulesets supply data and decisions through their
own implementations of these interfaces.
