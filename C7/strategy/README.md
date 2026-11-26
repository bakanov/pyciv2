# Strategy

A standalone Python package for turn-based strategy implementations. It has no
game, ruleset, engine, graphics, or UI dependencies.

## Public interfaces

- `strategy.interfaces.EventSource`: a resumable turn controller that emits
  presentation-neutral events. A graphical, text, network, or replay frontend
  can consume the same source.
- `strategy.interfaces.RandomSource`: the random operations a deterministic
  decision module may request. Inject an implementation; do not use ambient
  randomness in replayable logic.
- `strategy.grid.GridPoint` and `GridMap`: structural contracts for staggered
  maps. Models conform by exposing the documented attributes, without
  inheritance or registration.

## Algorithms

- `strategy.grid`: wrapped axis deltas, two distance metrics, rings, and
  duplicate-free rank traversal.
- `strategy.random`: a deterministic subtractive random sequence with integer
  ranges and list shuffling.
- `strategy.noise`: seeded two-, three-, and four-dimensional OpenSimplex noise.
- `strategy.height_map`: tiled multi-octave height fields, optional wrapping,
  polar attenuation, and percentile-based sea-level selection.

All state needed for deterministic behavior is explicit. Modules do not read
files, access a clock, import a renderer, or assume a particular kind of unit,
city, resource, or victory condition.

## Integration

Keep this package on the import path and depend only on its public contracts and
algorithms. A game owns its entities and rules; it does not modify this package
to add them. New generic algorithms belong here only when they have no imports
from a concrete game or ruleset.
