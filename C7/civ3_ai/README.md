# OpenCiv3 AI

This package contains **decisions**, not game rules. It is the intended starting
point for understanding or replacing nonhuman behavior. It has no rendering,
audio, scene, file-dialog, or other frontend dependency.

The rules engine supplies a mutable `GameState` and an injected seeded `Random`.
The AI reads that state and calls public rules functions to move, work, found,
research, trade, and fight. Those functions remain authoritative: the AI does
not get a separate combat, economy, visibility, or movement implementation.

## Turn flow

`CivilizationAI` implements `TurnDecisionEngine`. `TurnController` invokes it for
one nonhuman civilization at a time:

1. `strategic_ai.reevaluate_priorities` periodically ranks expansion,
   exploration, and war. It can declare war when expansion is exhausted.
2. `research.pick_ai_research` selects a rules-legal technology.
3. A trade session has a 25% chance to start. Technology offers precede resource
   offers. A human offer suspends the turn as `AITradePause`; the controller
   resumes it with the human's answer.
4. `production_ai` and `economic_ai` handle production and spending policy.
5. Units execute persistent plans. Each plan advances in bounded steps, so
   exhaustion, combat, blockage, and changed knowledge can trigger replanning.
6. `end_player_movement` commits the normal rules-engine phase. The AI cannot
   skip the invariants enforced there.

## Unit policy order

`CivilizationAI.choose_plan` is the central unit dispatcher:

1. Kings in regicide modes defend.
2. Settlers execute settlement or join-city missions and may recruit escorts.
3. Workers choose improvement plans.
4. A lone defensive unit in a city remains to defend it.
5. Units attack known barbarian camps when practical.
6. Settlers recruit eligible colocated escorts during both peace and war; this
   must precede ordinary war defense/offense so settlers cannot wait forever.
7. During war, city defense is considered before offense. During peace,
   exploration needs precede defense.
8. The fallback is city defense or fortification in place.

`UnitPlan` is a serializable union of `CombatPlan`, `DefensePlan`,
`ExplorationPlan`, `WorkerPlan`, and mission tasks. Saving and loading therefore
preserves intent, not only unit positions.

## Scoring and information rules

- **Combat:** `combat_ai.score_target` rewards empty enemy cities more than
  defended ones, values attacks near friendly territory, and subtracts squared
  distance. Only known occupied hostile tiles are candidates. Paths must be
  legal and reachable. Barbarians limit ordinary target searches to distance 4.
- **Workers:** `worker_ai.improvement_score` weighs food ×5, production ×3, and
  commerce ×1. Roads to known strategic or luxury resources receive +20.
  Resource-rich territory is considered before other owned territory; distance
  and current tile assignment value break priorities.
- **Settlement:** `settler_locations` scores city sites from terrain yields,
  freshwater, resources, overlap, distance, and reservations. Settler execution
  retargets blocked destinations instead of walking through illegal tiles.
- **Defense:** `defender_ai` scores city protection needs and reachable defensive
  positions. Persistent destinations avoid unnecessary reassignment.
- **Exploration:** `explorer_ai` uses known/visible information and persistent
  targets. It must not read hidden map knowledge to choose a destination.
- **Strategy:** `strategic_ai` compares expansion room, military support,
  borders, distance, and relative strength. Weighted random ranking uses the
  injected RNG, preserving replay determinism.

## Replacing the policy

Implement `TurnDecisionEngine`, inject it into `TurnController`, and emit the
same `AIUnitTurn`/`AITradePause` events. Use rules-engine commands for every
mutation. Keep random draws explicit and ordered. New heuristics should expose
small scoring functions with unit tests before being added to the dispatcher.

## Documentation standard

Every decision module should state its inputs, information restrictions, scoring
weights, tie-breaking, persistence, and cancellation behavior. Deterministic
map-order tie-breaking is preferred over hash/set iteration order.
