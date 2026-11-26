# Typed Python migration

The end state is the existing game implemented in typed Python, with no C#,
.NET, or Lua runtime/code dependency. Keep the Godot scenes and preserve the
existing game behavior. Passing the menu smoke test is only an intermediate
milestone; it does not prove completion of the game migration.

Linux x86-64 is the sole target for the game, launcher, CI, and exports.

## Migration complete

No project C# sources, C# project files, .NET solution, or Lua sources remain.
The engine, AI, importers, SAV/BIQ readers, decompressor, media readers, and
regression tests are typed Python. Eight `.cs` files under an archived Tix
runtime are Tcl color-scheme data, not C# source.

## Current Linux checkpoint

- The standard Godot release stages and launches the typed Python game on Linux
  x86-64. Staging and resource-pack verification reject legacy runtime files
  and non-Linux Python bindings.
- The Linux regression run passed all 718 Python tests with local Civ III
  media, including scenarios, map generation, snapshots, and art readers.
  The configured mypy check passed for 174 files.
- The graphical scenario smoke opened **Load Scenario**, selected Rise of
  Rome, and reached a playable human turn in the Python game.
- The graphical advisor smoke passed, including the Foreign advisor treaty
  rows and launching a completed spaceship from the Space Race report.
  Godot still reports leaked textures and resources when it exits.
- The final removal deleted the 67 C# engine sources, one remaining BIQ reader,
  51 legacy test sources, 30 SAV converter sources, five Blast sources, and
  three media readers after establishing Python coverage. The Python suite has
  741 tests, including new malformed-BIQ and Blast-header regressions. Strict
  mypy passes for 175 source files. Generated .NET output and the unused
  Python-to-C# world-generation bridge were removed as well.

## Verified now

- Removed all project C# sources and the .NET solution. Python now owns the
  complete runtime and test workflow; no C#-to-Python bridge remains. The final
  post-removal run passed 741 tests (15 skipped), and strict mypy passed for 175
  files. The regression suite covers the legacy behaviors by gameplay subsystem;
  C#-only implementation tests for its binary heap and edge walker have no
  Python equivalent because those implementation types no longer exist.

- Typed `amb` decodes Civ III ambient-sound files: MIDI-timed unit-animation
  sound effects with speed/volume randomization. It parses the prgm/kmap/glbl
  chunks and the embedded MIDI track (tempo, SMPTE offset, time signature, and
  note/control/program events), preserving the legacy tick-to-seconds timing,
  the 127-to-100 volume rescale, and the 6%-per-100 speed scaling, plus the
  ArcherRun missing-wav fix. Files whose sound tracks outnumber their prgm/kmap
  chunks skip the extra tracks; the legacy reader crashes on these via
  `Skip(i).First()`. Seven synthetic-fixture tests cover timing, normalization,
  delay sorting, the broken-file fix, chunk mismatches, and malformed input.
  All 726 local .amb files decode (2,612 effects) and strict mypy passes. This
  completes Python parity for ConvertCiv3Media's readers (PCX, FLC, AMB); the
  C# readers remain until the legacy test project is ported. The repository-wide
  count stays 157 C# sources, with 68 in the migration queue.

- Direct combat starts a civilization's first Golden Age when a BIQ unit with
  the Golden Age ability defeats another civilization. The tile-yield bonus
  lasts for the configured number of economic rounds and survives Python
  save/load. The human player gets a combat notice.

- Typed direct combat honors the winning BIQ prototype's configured capture
  result. A successful roll creates that unit with the defeated unit's
  nationality, using the winner's tile and zero remaining movement.

- The retained legacy calendar delegates turn-to-date and date-to-turn
  conversion to the typed Python calendar. Sequential legacy lookups share
  cached batches of dates.

- Removed the C# PediaIcons parser. The legacy importer reads the catalog
  through the game's typed Python parser, using the import's selected code page.

- Removed the C# OpenSimplex implementation and height-map adapter.
  The retained diagnostic image test reads height samples directly from typed
  Python. The legacy generator also uses Python for landform selection,
  retries, continental shelves, age-dependent elevation, biome regions, vegetation,
  river growth, generated flood plains, resource placement, bonus grassland,
  starting locations, and barbarian camps. The C# adapter passes the loaded
  rules to Python and reconstructs the legacy map from the generated result.
  The bridge lives in `scripts/legacy_world_bridge.py` and shares the game’s
  terrain pipeline from landform selection through flood plains. Starting-location
  scoring also shares the game's natural terrain yields and government modifiers.
  The legacy integration tests cover both rulesets with flood plains and
  rulesets that omit that terrain.
  Running the deferred map-generation tests requires `python3` on PATH.

- Removed bundled Lua source and the Lua interpreter. The Python game and
  deferred C# tools share JSON catalogs in `C7/GameModes`. The legacy engine
  resolves built-in rule identifiers directly. The ransack fixture supplies
  its custom formula through a typed delegate.

- Retired the legacy Godot gameplay scene and its 40 remaining C# sources.
  The playable Godot project uses the Python main menu, gameplay scene and
  autoloads. The solution still groups the legacy engine, tools and tests
  independently of the Godot runtime.

- Added typed packaged-JSON decoding for eight foundational rule groups using
  the existing BIQ model types: 83 technologies, 26 resources, 6 citizen types,
  13 worker jobs, 8 governments, 8 difficulties, 5 world sizes and 4 experience
  levels. String IDs resolve to positional indices with duplicate/missing-ID
  checks; technology flags, resource categories and worker orders are validated.
  Technology icon paths are retained separately. The narrower legacy JSON
  government schema receives explicit defaults for omitted BIQ fields. Strict
  mypy and a real standalone-catalog decode pass. Terrain/unit/building/global
  rules and complete scenario assembly remain pending, so this does not yet
  enable standalone startup. C# source count remains 338.

- Ported the standalone Lua rules modifier into typed Python: all 27 replacement
  art mappings, supported-unit filtering, Civilopedia placeholder paths and
  unsupported-upgrade removal. The packaged JSON rules load without Lua and
  retain their original data; a lightweight real-catalog check transforms 124
  units into 27 supported units. Python map rendering now selects standalone
  unit art explicitly, and standalone animation loading permits absent
  PediaIcons because replacement names do not require it. Strict mypy and
  compilation pass. This is not complete standalone startup: the typed JSON
  rules-to-scenario importer and packaged art remain outstanding. Legacy Lua
  scripts remain while the C# loader still consumes them. C# count is 338.

- Converted the remaining four game-owned PocketPy adapters to py4godot:
  Advisors, GameViews, StatusMenu and SpriteAtlas. Navigation now operates on
  the attached node; Palace navigation invokes initialization, and StatusMenu
  reads typed contacts when the Python game is active. Remaining scene references
  use Python texture widgets. Removed unused Civ3TextureButton, Civ3HSlider,
  Civ3VSlider, Civ3RangeTheme and ICiv3Range C# files: 338 C# sources remain.
  Syntax compilation and reference audit pass; controller runtime checks are
  deferred at this milestone. The PocketPy add-on was subsequently removed.

- Science advisor and technology cards now use py4godot backed by an immutable
  typed report: known/current/queued/available/blocked states, research estimates,
  civilization-filtered unit unlocks, building/resource/worker effects, optional
  markers, and scenario tree/grid layouts. Added era navigation and turn-guarded
  research selection with Shift-click queue append. Corrected science background
  palette transparency. Removed `ScienceAdvisor.cs` and `TechBox.cs`: 343 C# files
  remain. Compilation and strict core mypy pass; the post-removal native check
  passes card rendering, portraits, layout toggle and era navigation. Research
  click/queue interaction coverage and broader regressions remain deferred.
  Native shutdown resource leaks remain.

- Domestic advisor now uses py4godot with typed city/economy snapshots,
  spending sliders and step buttons, city navigation, revolution confirmation
  and post-anarchy government selection. Transition deadlines persist in save
  format 3, with explicit v1/v2 upgrades. Removed `DomesticAdvisor.cs` and its
  unused legacy popup setter call: 345 C# source files remain. Compilation and
  strict core mypy pass; a focused native check passed rows, portraits, spending,
  close and reopen. Government transitions and save upgrades still need runtime
  regression coverage. Native shutdown resource leaks remain.

- Migration workflow: migrate larger coherent batches, retain lightweight
  syntax/type checks, and defer broad regression runs until batch boundaries.

- Government eligibility and anarchy-duration rules now have typed Python
  implementations. Eligibility excludes transition governments and unknown
  prerequisites; duration preserves the two RNG draws, empire-size factor,
  Religious two-turn exception and AI cap. Corruption and anarchy share the
  extracted adjusted-city-limit formula. Invalid zero city limits fail explicitly
  before consuming RNG. Ten government/corruption/domestic tests and strict mypy
  pass. These are calculations only: persisting transition deadlines, selecting
  the post-anarchy government and Domestic advisor controls remain pending.

- Added a typed Domestic advisor snapshot using existing city/economy functions:
  food, production, commerce, maintenance, citizen moods and production names,
  plus treasury, government, spending rates and reconciled income/expenses with
  diplomatic payments. Unlike the legacy placeholder, maintenance rows use real
  calculated values. Eleven focused domestic/advisor/accounting tests and strict
  mypy pass. Snapshot tests cover city filtering, retained resident details and
  income minus expenses equalling net gold. The Domestic advisor UI and government
  change flow still need porting; its C# implementation remains as reference.

- Removed unreferenced `Civ3Checkbox.cs`; preferences and player setup already
  reference its Python replacement. Post-removal main-menu/preferences and full
  configurable New Game native smokes pass with no Python exceptions or script
  errors. There are now 346 C# source files. Native shutdown leaks remain.
  Resource-deal audit clarified an earlier migration note: legacy
  `AI/Pathing/TradeNetwork.cs` counts owned connected deposits only, and resource
  agreement records are used by import/display, not network availability.
  Resource transfer effects are therefore an existing unimplemented feature,
  not a missing port of working legacy behavior.

- Recurring passage/protection agreements now set both relationship flags;
  agreed peace applies the existing peace transition and clears contact refusal.
  Passage expiry clears both grants only after the last passage agreement ends.
  One-way bilateral treaties and peace with locked enemies are rejected before
  mutation. Nineteen lifecycle, controller, payment and diplomacy tests pass;
  strict mypy passes. Resource transfers, alliance/embargo effects and deal
  negotiation remain unfinished. C# source count remains 347.

- Agreed recurring deals can now be registered as mirrored relationship records,
  with pair/current-turn validation before mutation. TurnController expires deals
  before presenting/processing a nonbarbarian player's movement phase. Both
  records expire together, deliberately fixing legacy AI-only, one-sided expiry
  that could leave asymmetric payments; peace/protection and locked-alliance
  exceptions remain. Eleven focused lifecycle/controller/payment tests pass and
  strict mypy passes. Tests cover atomic rejection, exact boundaries, payment
  removal and no RNG consumption. Resource/treaty effects, negotiation and legacy
  save import remain unfinished; registering a record alone does not implement
  those effects. C# source count remains 347.

- The Foreign advisor Trades tab now displays stored recurring gold/resource
  agreements with their direction and known-rival names. It refreshes to the
  normal empty-state message when agreements are removed. Five focused report
  tests and strict mypy pass; the graphical advisor smoke verifies inbound gold,
  outbound resources and clearing, alongside all four advisor screens. Removed
  `AdvisorReportData.cs` after verifying no remaining references; the post-removal
  native smoke passes. There are 347 C# source files left. Displaying agreements
  does not complete their lifecycle: registration, expiry, resource effects and
  negotiation remain pending. Native shutdown resource leaks remain.

- Stored recurring gold deals now contribute incoming/outgoing amounts to typed
  player commerce and treasury settlement, including players without cities.
  Science income remains independent of payments. War declaration clears both
  directions' deal lists, matching legacy cancellation. Sixteen focused economy,
  treasury and diplomacy tests pass, including mirrored accounting, settlement
  and cancellation; strict mypy passes. Registration, expiry during turn
  processing, resource effects, advisor display and negotiation remain pending.

- Diplomatic relationships now own typed recurring-deal lists. Save format 2
  round-trips those lists and payloads; format 1 is upgraded only at its known
  relationship fields, preserving strict schema checks and the active human
  turn/RNG. Tests reject v1 files carrying v2 fields and v2 files missing deals.
  All 13 focused save/deal tests pass with real media, strict mypy passes, and
  the native compressed Rome save smoke passes. Deal registration, lifecycle,
  treasury and advisor integration remain pending. C# sources remain 348.

- Added typed recurring-deal values, directional counterparts, expiry policy
  and diplomatic gold accounting in `openciv3.recurring_deals`. Counterparts
  preserve the original start turn, fixing the legacy registration typo that
  substituted the payment amount. Four tests cover boundaries, peace/protection
  and locked-peace exceptions, mirrored payloads, accounting, invalid payments
  and typed-codec round trips; strict mypy passes. This is not yet attached to
  relationships, treasury, turn processing or the Foreign advisor. Game-state
  integration requires an explicit save-schema migration because version-one
  decoding currently requires exact dataclass fields. C# sources remain 348.

- Advisor icons and portraits now use a typed `MediaCatalog.atlas_texture`
  resolver instead of hard-coded PCX paths. It applies merged catalog paths,
  atlas coordinates, transparency and shadow flags without mutating the catalog.
  Two tests verify classic/standalone PNG routing, inherited layout settings,
  portrait coordinates and invalid descriptors; strict mypy passes. The real-
  media graphical advisor smoke passes again. This verifies standalone descriptor
  selection, not complete standalone rendering: the required packaged images
  were not present in this checkout, and the standalone portrait catalog still
  inherits classic paths. Existing native shutdown leaks remain.

- Culture, Trade, Military and Foreign advisor screens now use py4godot and
  typed report snapshots, with their existing keyboard shortcuts in Python
  gameplay. Portraits, resource/unit icons, military support, culture rates and
  known-rival treaties/leaders are populated. Foreign tabs now have visible
  captions; the Trades tab explicitly reports unsupported recurring agreements
  rather than implying none exist. Native smoke verifies all four pages, tabs,
  close/reopen and icons; screenshots were inspected. All 544 non-world tests
  pass. The C# data adapter is retained as a reference for its unported recurring
  deals branch; 348 C# sources remain. No Python/script errors occurred in the
  final native run; existing shutdown resource leaks remain. Domestic/science
  advisor UI, recurring deals and standalone icon routing still need work.

- `openciv3.advisor_reports` now produces immutable culture, military, resource
  and foreign-relations snapshots from typed game state. Culture uses the current
  owner's accumulation; military counts share the existing support calculation;
  resources distinguish controlled deposits from capital-connected deposits and
  hide unrevealed/bonus resources; foreign rows exclude unknown, defeated and
  excluded civilizations. Four focused tests verify filtering, refresh, snapshot
  isolation, support and resource connectivity. Strict mypy passes. Advisor UI
  adapters still need porting, and recurring diplomatic deals remain a separate
  missing state feature; the C# advisor adapter is retained until replaced.

- The existing static Wonders, Space Race and Demographics screens now use
  py4godot and Python texture widgets. Their keyboard actions open them lazily
  from Python gameplay; closing and switching to another report hides the prior
  screen. A graphical smoke verifies all three actions, textures, exit buttons
  and exclusive switching to Victory Status. Screenshots were inspected; opaque
  background palettes are decoded without unit-shadow treatment. These screens
  still contain only their legacy art/titles, not newly implemented statistics.
  No Python exceptions or script errors occurred; native shutdown leaks remain.

- Palace now uses the typed placement model through py4godot view/rendering
  adapters, opened from Python gameplay by button or keyboard. Art loads lazily;
  unavailable standalone palace art shows a recoverable message. Mouse preview,
  placement, culture switching, exclusive switch buttons and placement retention
  across closing/reopening pass a graphical smoke using real mouse dispatch.
  Visual verification corrected palette handling for the background and sprites.
  The standalone error/retry path and Victory Status regression also pass with
  no Python exceptions. All 540 non-world tests and strict typing for the palace
  model pass. Removed the two C# views and C# palace parser; 348 C# source files
  remain. Placements remain scene-local, matching the legacy behavior. Existing
  native shutdown resource leaks remain.

- Palace configuration and placement rules now have a typed Python model in
  `openciv3.palace`: culture art, left-to-right prerequisite bits, shared sprite
  coordinates, available slots, hover hit testing, placement and draw ordering.
  Culture switches retain already placed art and clear stale previews. Four
  tests cover mixed-culture placement, prerequisite unlocking, duplicate
  prevention, malformed configuration, missing coordinate defaults and the
  supplied five-culture/17-building PalaceView.txt. Strict mypy passes. The
  palace UI still uses C# and must be connected to this model before its legacy
  implementation can be removed; the source count remains 351.

- Victory Status now has a typed, read-only report model and py4godot view,
  reachable from Python gameplay through the Victory button and existing keyboard
  action. Domination/conquest follow enabled scenario flags; score and turn-limit
  rows use the typed evaluator. Rankings exclude unknown and defeated rivals.
  Tests cover visibility, condition flags and refreshed values. The graphical
  smoke verifies populated rows, closing and reopening by keyboard without row
  duplication. Visual inspection caught and fixed opaque PCX background decoding.
  Strict mypy and all 536 non-world regression tests pass. The superseded C# view
  is removed: 351 source C# files remain. Native shutdown leaks remain; other
  legacy game-view/advisor adapters are still pending.

- Removed superseded `ScenarioDraft.cs` and `CivilizationDraft.cs` after checking
  remaining C# and scene references. There are now 352 C# source files excluding
  generated output and bundled tools. The scenario smoke now explicitly presses
  Load Scenario and checks its dialog before selecting the real BIQ; selection,
  portrait, cancellation, commit and repeated reload checks pass. The graphical
  main-menu smoke also passes using mouse input to open the dialog with PocketPy
  disabled and no C# runtime. Neither run reports Python exceptions or script
  errors; existing native shutdown resource leaks remain.

- Credits and its automatic scroller now use typed py4godot scripts. The scene
  uses Python texture widgets, removing its remaining PocketPy/C# dependencies.
  A graphical standard-Godot smoke opens Credits from the production menu,
  verifies text and background loading, observes automatic scrolling and the
  pause after manually scrolling upward, and returns through the exit button.
  The screenshot was visually checked. Existing native shutdown leaks remain;
  optional missing asset-credit/Markdown files retain their prior fallback.

- Configurable New Game now uses py4godot world/player adapters and the typed
  generation pipeline. The graphical smoke verifies missing-rules recovery,
  seed validation, world choices, opponent controls, preferences persisted to
  disk, and entry into generated gameplay. Screenshots show readable scenario
  text using the fixture's explicit encoding; user settings are untouched.
  All 534 non-world regression tests pass. Native shutdown resource leaks remain.
  The superseded `WorldDraft.cs` and `PlayerDraft.cs` have been removed after
  checking that no remaining sources or scenes reference them. There are now
  354 C# source files, excluding generated output and bundled tools.

- Quick Start now uses py4godot and the typed generation/setup pipeline; its
  scene no longer references `WorldDraft.cs`, `PlayerDraft.cs` or `C7Game.tscn`.
  Saved world/player/victory preferences are read by typed `quick_start` code,
  generation runs on a Python worker thread, and the main thread publishes the
  completed game and enters `PythonGame.tscn`. Failures show a recoverable dialog.
  A graphical smoke pressed the production main-menu button, checked a missing-
  rules error and return to menu, retried successfully, verified rendered units
  and validated the initial autosave. The capture was visually checked. A late
  button callback after scene teardown is now harmless. All 534 non-world tests
  and strict mypy for the pure adapter pass. Existing native shutdown leaks
  remain. At this milestone there were 356 C# source files remaining, excluding build
  outputs and tool directories; some are already superseded reference code.

- Typed `new_game` now selects unique opponents with the legacy seeded RNG,
  honors empty opponent slots, assigns generated starts, initializes players,
  starting units and expansionist scouts, and publishes a normal `GameState`.
  Capacity errors and missing starts fail explicitly; shared rule/setup drafts
  are not mutated. Generated-game tests found a city, completed a round and
  round-tripped a save. A graphical standard-Godot smoke rendered the actual
  starting units, processed End Turn and validated turn-zero/turn-one autosaves.
  Its screenshot was visually checked. This exposed missing art entries in the
  configured partial mod catalog; unit art now falls back through lower-priority
  PediaIcons catalogs while retaining mod overrides. Regression coverage verifies
  that precedence. All 532 non-world tests pass, including five new tests;
  the unchanged 42-test world group passed in the previous milestone. Strict
  mypy passes for the setup and media modules. Native shutdown leaks remain.
  New Game/Quick Start menu adapters are still legacy and need replacement.

- Typed `world_generation.generate_world` now runs every terrain-generation
  stage in production order using validated `WorldSettings` and a `RuleCatalog`.
  It records shape retry/fallback status and exposes incomplete starting-location
  allocation explicitly. Starts are stored as unassigned typed map placements;
  civilization assignment and initial units remain setup responsibilities.
  Start scoring uses the default government, no known technologies and no
  civilization traits through the shared tile-yield implementation. Real
  Conquests-rule integration tests cover repeatability, textures, resources,
  rivers, grassland bonuses, starts and camp exclusion, plus disabled barbarians
  and insufficient starts. The graphical smoke now uses this single pipeline
  and its capture was visually verified. Strict mypy passes. All 569 tests
  pass in two groups (42 world tests and 527 others); the initial single-process
  full-suite run was terminated before completion, so it is not counted as a
  passing run. Existing native shutdown leaks remain. New Game/Quick Start setup adapters
  still need replacement before this can be entered from the menu.

- Typed `world_textures` now assigns base-terrain sheet IDs and junction indices
  from N/NW/NE/center tiles, preserving flood-plain-to-desert normalization,
  missing-neighbor coast fallback, water variants and seeded draw order. All
  4096 terrain combinations for each of two seeds match the original C# class,
  including its 184 unsupported combinations. Tests cover positional weights,
  edge behavior, metadata preservation and all generated landforms. All 565
  tests and strict mypy pass. A graphical standard-Godot smoke generates shape, elevation,
  biomes, vegetation, rivers, flood plains and textures, then renders through
  the production Python map view. The capture was visually checked for terrain
  transitions, coasts, features and rivers. Existing native shutdown leaks
  remain. Generated-game setup/UI integration is still unfinished.

- Typed `world_starts` scores candidate starts with the original food/shield/
  commerce weights, doubled immediate neighborhood, coast/river bonuses and
  same-continent surroundings. Yield evaluation is supplied by the caller for
  the default government with no known technologies. Selection preserves
  stable score ties, luxury quotas, progressively relaxed continent size and
  spacing, and seeded final shuffle. It returns an explicit completion flag
  instead of hiding a shortfall; zero-distance settings cannot duplicate a
  start. Typed `world_extras` places bonus grassland and initial barbarian camps
  with the original seeds, eligibility and activity-count rounding. Tests cover
  scoring weights, fallback/shortfall, uniqueness, camp spacing/start exclusion,
  rare resources, tiny components and preservation of existing tile flags.
  All 561 tests and strict mypy pass. The embedded-Python smoke selects twelve
  unique starts and adds bonus grassland and camps after resource placement.
  Existing native shutdown leaks remain. Terrain textures and generated-game setup
  integration remain unfinished; this does not yet enable New Game.

- Typed `world_resources` now places luxury, strategic and bonus resources
  using the typed resource catalog and terrain permissions. It preserves
  seeded shuffle/draw order, civilization-scaled appearance, luxury continent
  clustering, strategic spacing, minimum island sizes, coastal access and
  terrain-weighted bonus probability. All four full-map reference hashes and
  resource counts match the unchanged legacy methods (two seeds, four/twelve
  civilizations). Tests also cover forbidden terrain, tiny components, bonus
  adjacency/occupation, coastal accessibility and invalid input. The port
  retains legacy placement-attempt counting, so repeated cluster selection
  need not produce the requested number of distinct deposits. Strict mypy
  passes, as do all 554 tests. Godot's embedded Python matches resource hashes
  for both seeds; existing native shutdown leaks remain. The checked-in
  fixtures and production port require no .NET runtime. Starting locations,
  barbarian camps, bonus grassland, textures and
  setup integration remain before generated worlds are playable.

- Typed `world_rivers` now grows rivers from shuffled inland elevated tiles,
  applies the ocean-coverage cap, preserves depth/branching/tie rules and RNG
  order, mirrors diagonal edge flags, and derives cardinal river crossings.
  Flat riverside desert converts to flood plains. Six complete reference
  outputs from the unchanged legacy methods match exactly, including all eight
  crossing flags and final terrain, across two seeds and all ocean settings.
  The original neighbor-minus-current height score is intentionally preserved
  despite its misleading descent comment. Unwrapped edges do not mutate a
  shared missing-tile sentinel; boundary tests verify repeatability and
  reciprocal crossings. Tests also cover freshwater access, no sources, a
  zero river cap, invalid coverage and flood-plain eligibility. Strict mypy
  passes, and all 550 tests pass. Godot's embedded Python matches complete
  river/flood-plain hashes for both seeds; existing native shutdown leaks
  remain. Reference fixtures require no .NET runtime. Resource placement,
  starting locations, terrain textures and setup integration remain unfinished.

- Typed `world_biomes` now partitions flat land with shuffled 16-step walks,
  delayed probabilistic expansion and isolated-region cleanup. Region IDs stay
  in generation data rather than changing the saved tile schema. Temperature
  and aridity select plains, desert, tundra or grassland for each region;
  tundra receives the grassland transitions required by terrain textures.
  `MapRandom.shuffle` preserves the original forward shuffle and RNG order.
  All 18 checked-in reference outputs (two seeds, all temperatures and climates)
  match the unchanged C# methods exactly, including full region and terrain
  hashes. Tests also cover isolated land, all-water maps, invalid region input
  and empty/singleton shuffles. All 546 tests pass; both new/updated modules
  pass strict mypy. The native smoke matches region and terrain reference
  hashes for both seeds in Godot's embedded Python. Existing native shutdown
  resource leaks remain.
  The reference harness was temporary; production and fixture tests need no
  .NET runtime. Rivers, resources, starting locations, terrain textures and
  setup integration remain before generated maps are playable.

- Typed `world_vegetation` now places forests, jungle and marsh using the
  original climate-dependent moisture bands, latitude limits and map RNG.
  Tundra forests are pine; other forests retain the original 40% pine roll.
  Terrain permissions are configurable typed data with the original civ3
  defaults, requiring no Lua runtime. Generation preserves water, elevated
  terrain, base terrain and unrelated tile flags. Four focused tests cover
  climate thresholds, permissions, RNG consumption, latitude, pine flags and
  repeatability; all 542 tests and strict mypy pass. The native height-map smoke also
  exercises vegetation for all three climates after elevation generation.
  Existing native shutdown leaks remain. Biome regions and the remaining
  generation/setup stages are still needed before New Game is operational.

- Typed `map_random` and `world_elevation` preserve seeded System.Random
  behavior and age-dependent hills, mountains and nonadjacent volcanoes.
  Checked-in legacy vectors verify random sequences including extreme Int32
  seeds and six complete elevation fields. These vectors pass in both the
  Python test suite and Godot's embedded Python without a .NET runtime.

- Reverified the existing py4godot main-menu port in standard Godot. The menu
  smoke now explicitly requires the py4godot extension and rejects a loaded
  PocketPy extension. A graphical run using mouse input opened Load Scenario
  at the configured `Conquests/Scenarios` directory; closing and reopening also
  passed. The captured dialog shows the BIQ files. The headless signal test
  passed as well. Existing native resource/texture shutdown leaks remain.

- Typed `world_shape` now converts normalized height fields to staggered
  grassland/coast/sea/ocean tiles, labels land and water components (including
  wrapped seams and land-strip barriers), applies the original landform
  acceptance criteria and retries with the original seed offset/Int32 wrapping.
  The final candidate is explicitly marked unaccepted on bounded fallback.
  Coastal shelves use two passes, ensuring land borders coast and coast never
  borders ocean. Odd map dimensions shrink without mutating the selected size.
  Tests cover topology, freshwater connectivity, shelf transitions, acceptance,
  fallback, deterministic retries and successful generation for every landform.
  Seven new tests bring the full suite to 534 passing tests.
  Seed-zero 100x100 maps for four civilizations passed in two attempts for
  Archipelago, one for Continents and two for Pangaea. Strict mypy passes and
  standard Godot's embedded Python generates all three shapes while checking
  shelf and continent invariants. These remain intermediate maps without
  biomes, rivers, resources, starts or assigned textures, so New Game/Quick Start
  are not yet operational. Existing native shutdown leaks remain.

- World-generation foundations now have typed, renderer-independent Python
  OpenSimplex and HeightMap implementations. The port preserves 2D/3D/4D
  contribution tables, signed 64-bit seed arithmetic, eight-octave sampling,
  cylindrical/toroidal wrapping, optional polar suppression, normalization and
  sea-level thresholds. Original public-domain attribution is retained. A
  one-time reference harness compiled the unchanged legacy classes to produce
  checked-in vectors: all 720 noise values match exactly, as do seven complete
  height-field hashes and all associated sea levels. Tests consume constants
  and require no .NET runtime. Four tests bring the full suite to 527 passing
  tests; the three new modules pass strict mypy. Standard Godot's embedded
  Python also matches every reference sample/hash/threshold exactly in the
  headless height-map smoke. Existing shutdown leaks remain in its log.
  Quick Start and New Game still
  depend on the remaining terrain/biome/resource/start-location generation and
  setup ports; this milestone does not make those menu paths operational.

- Python autosaves now run once per presented human turn after queued movement,
  using `SaveFolder/Auto/Auto-Turn-NNN.c7py`. Turn zero is retained even when the
  configured later-turn count is zero; subsequent saves honor the existing
  0–99 preference. New games clear only recognized Python autosaves after a
  successful replacement snapshot, and pruning ignores manual saves, legacy
  files and symlinks. A newly written snapshot is retained when loading an older
  turn. Turn zero updates `LastWorldSave` without changing the latest manual-save
  location. Write failures leave previous saves intact and are reported without
  stopping gameplay. Six tests bring the suite to 523 passing tests, and strict
  mypy passes for `autosave`. A full graphical Rome round validates initial and
  next-turn snapshots, game invariants and the remembered initial-world path.
  Native fixtures now use isolated temporary settings and autosave directories.
  The native filesystem-failure smoke confirms the player retains control and
  sees an error, and the graphical manual save/menu-load regression also passes
  with autosaves enabled. Existing shutdown resource leaks remain.

- Python gameplay now exposes Save Game through a native filesystem dialog,
  remembers the saved location and disables saving outside the presented human
  turn. Main-menu Load Game filters `.c7py` files, validates a complete snapshot
  before publishing it and resumes `PythonGame` with its saved controller/RNG.
  Resuming does not rerun routes already processed in the saved human turn.
  Invalid files and unsupported legacy formats show a recoverable menu error;
  Load Game no longer enters the C# gameplay scene. A graphical smoke uses the
  actual Save button/dialog confirmation, returns to the main menu, opens Load
  Game, rejects legacy/corrupt inputs, resumes a real Rome snapshot, and resaves
  it with identical game state, RNG and AI plans. It also checks the AI-turn save
  gate and runs with isolated temporary settings/files. Save-dialog and resumed
  game captures were inspected. The full suite still passes 517 tests and strict
  mypy passes for the runtime/save core. The graphical main-menu regression
  also confirms Load Scenario still opens and reopens its dialog at the scenario
  directory. Native shutdown leaks remain recorded.

- A versioned Python save core now stores a self-contained snapshot of typed
  scenario rules/raw records, map, players, cities, units and their orders,
  visibility, diplomacy, history, victory, ID counters, AI plans/strategy and
  the full random-generator state. Saves are restricted to a presented human
  turn. Loading reconstructs only types permitted by trusted model annotations,
  validates field shapes and game invariants, restores the controller token and
  reestablishes the shared map. Files use gzip JSON with bounded reads and an
  atomic replace after flushing, preserving an existing save if replacement
  fails. Six tests cover independent round-trips, cached Gaussian RNG state,
  identical next-round events/state, atomic failure, malformed input and the
  real Rome scenario without reopening source BIQs. The full suite passes 517
  tests and both save modules pass strict mypy. A standard-Godot headless smoke
  also round-trips the real Rome game through a compressed file using embedded
  Python; existing shutdown leaks are recorded in `.tools/savegame-smoke.log`.
  This is a new versioned Python
  format, not a legacy C# JSON/ZIP or Civilization III SAV importer. Save/load
  UI wiring and autosaves are covered by the newer milestones above.
  Compatibility imports remain unfinished.

- Worker cancellation now uses a typed `StopWorkRequest` and a native Python
  gameplay confirmation dialog. Clicking a working unit or using Wake shows
  the job and remaining turns; Cancel preserves the job and its accumulated
  work, and confirmation clears work without refunding movement. Confirmation
  revalidates the selected worker, ownership, live turn, position, job and
  progress, so stale dialogs cannot cancel a changed job. Three new tests bring
  the suite to 511 passing tests; strict mypy passes for `human_units`. The
  graphical worker smoke verifies automatic selection, the click-triggered
  prompt, cancellation, continuing animation, reopening via Wake and confirmed
  stopping. Its dialog capture was inspected. The general graphical unit smoke
  also passes; it now asserts fortified-unit reselection and waits for the next
  rendered frame before clicking Wake, after an earlier Wake click failed.
  Existing shutdown leaks remain.

- Human turns now automatically select and center an idle unit after persistent
  movement orders resume. This initialization runs once per turn, so repeated
  notifications preserve subsequent manual selection and the Wait queue. End
  Turn clears selection and deferred units; the next turn starts fresh. Empty
  or inactive turns leave no selection and busy units retain their orders.
  Four additional tests, including route continuation before selection, bring
  the suite to 508 passing tests; strict mypy passes for `human_units`.
  Graphical unit-order, worker, founding and disband smokes pass, and the full
  graphical route smoke verifies initial selection, clearing at End Turn,
  resumed movement and automatic selection on the next human turn. Existing
  shutdown leaks remain in the smoke logs.

- Successful Python unit orders now advance selection when the selected unit
  is exhausted, fortified, working, following a route or removed. Units still
  available for orders retain selection. This runs after movement, Skip,
  Fortify, Start Work, founding and disbanding; it centers the newly selected
  unit without interfering with manual inspection or Wake. No eligible units
  clears selection, and inactive turns cannot trigger selection. Three engine
  tests bring the suite to 504 passing tests, with strict mypy passing for
  `human_units`. Graphical selection/order and worker smokes verify automatic
  advancement and reselection for inspection/cancellation. Founding and disband
  graphical smokes also pass with selection moving to another live unit after
  removal. Existing shutdown resource leaks remain in all four logs.
  Animation-aware delays remain pending; turn-start selection and the worker
  cancellation prompt are covered by the newer milestones above.

- Python gameplay now has Next Unit and Wait controls. Next Unit cycles owned,
  living units with movement remaining, excluding fortified units, workers with
  jobs and units following routes. Wait preserves movement and defers selection
  until other available units have been considered, then returns deferred units
  in FIFO order. The queue drops removed or newly busy units and resets each turn.
  Selection centers the camera, and both controls are disabled outside the human
  turn. Four new tests bring the suite to 501 passing tests; strict mypy passes
  for `human_units`. The graphical unit smoke passes actual mouse clicks on both
  new controls, plus existing selection/orders and turn gating; the screenshot
  was inspected. Shutdown leaks remain in `.tools/human-units-smoke.log`.
  Automatic post-order selection is covered by the newer milestone above.

- Typed `unit_animation` now drives Python map poses: default/initial fortified
  units hold the final frame as in the legacy tracker, newly fortified units
  play a transition, and worker jobs loop their matching FLC actions using
  file frame timing. Movement-derived facing handles all eight directions and
  wrapped seams. Visible active animations request redraws at up to 20 Hz;
  idle poses do not keep redrawing. Dead-unit pose entries are pruned. Four
  tests bring the suite to 497 passing tests, and strict mypy passes for the
  timing module. The graphical worker smoke asserts frame advancement during
  work and successful cancellation, and its capture was inspected. The
  existing graphical selection/fortify/wake/move/skip smoke also passes.
  Shutdown leaks remain in their logs. This does not yet animate movement
  between tiles or combat sequences, and facing during combat is still pending.

- Human Disband is wired into Python gameplay with a read-only outcome quote,
  confirmation, cancellation and revalidation. The quote shows the shield
  reward, recursive cargo loss and potential civilization elimination. Commands
  require a currently selected owned unit, an active turn and DISBAND capability;
  changed location/reward/cargo/turn invalidates confirmation. Shield reward
  calculation is shared with the existing removal engine. Four tests bring the
  suite to 493 passing tests, and strict mypy passes for the changed engine
  modules. The graphical disband smoke verifies selection, confirmation opening,
  cancellation, actual removal, cleared selection and game-state validation;
  its five-shield garrison reward screenshot was inspected. Shutdown leaks
  remain in `.tools/human-disband-smoke.log`.
- Legacy worker-effect inspection confirmed that planting forests, clearing
  damage and the remaining installation jobs have no completion effects in
  the current legacy Lua callbacks either. They remain explicitly unfinished;
  no invented effects were added as part of this migration step.

- Human movement orders now store `Unit.goto_destination`, retain it after
  movement exhaustion and replan against current state at each human turn.
  Arrival, blocked routes and combat interruptions clear the destination;
  Wake, Skip and replacement missions cancel it. `HumanUnits.continue_routes`
  runs at most once per turn and the gameplay HUD displays retained destinations
  and interrupted orders. Four new tests cover multi-turn arrival, cancellation,
  changed terrain and turn guards, bringing the suite to 489 passing tests.
  Strict mypy passes for the modified unit, mission and human-order modules.
  The graphical `human_routes_smoke.gd` also passed: an actual mouse-issued
  route resumed after a full Rise of Rome round, and game-state validation
  passed. Headless synthetic mouse selection did not work, so this integration
  check requires graphical Godot. Shutdown leaks remain recorded in
  `.tools/human-routes-smoke.log`. Save-file persistence and animated movement
  remain unfinished.

- City management now supports explicit resident selection and reassignment to
  unlocked specialist jobs or available worked tiles. Typed `citizen_orders`
  checks resident identity, city membership, rank-two work radius, territory
  ownership, city centers and exclusive tile use. It preserves nationality
  and population and recalculates moods; human city commands add turn and
  ownership guards. The UI displays current jobs/moods and specialist yields,
  then refreshes assignments and map labels after applying a change. Four
  tests bring the suite to 485 passing tests; strict mypy passes for the new
  rules and human city wrapper. The graphical city smoke reassigns a Roman
  resident as an entertainer and validates game state, alongside existing
  hurry/production checks. Its updated screenshot was inspected. This uses
  tile-coordinate choices; the full graphical city work map and automatic
  reassignment control remain unfinished. Shutdown leaks remain reported in
  `.tools/human-city-smoke.log`.

- Python gameplay now exposes an Economy dialog with science/luxury spending
  in 10% steps, the tax remainder, treasury, net income, science/luxury output,
  maintenance and unit support. Typed `HumanEconomy` validates the current human
  turn, rejects stale rate snapshots and combined spending above 100%, then
  recalculates moods and refreshes forecasts/map labels. Applying rates does
  not advance turns or spend treasury funds. Four tests bring the suite to 481
  passing tests; strict mypy passes for `human_economy`. The graphical economy
  smoke opens the dialog through mouse input, blocks 110% spending, applies
  60% science/30% luxury/10% tax, verifies forecast changes and validates game
  state. Its screenshot was inspected. Shutdown resource leaks remain in
  `.tools/human-economy-smoke.log`. Broader advisor UI and remaining migration
  requirements are still unfinished.

- Python gameplay now has a Research dialog showing the current target,
  invested science, free discoveries, eligible-era targets, prerequisite order,
  remaining science and next-discovery estimates. Typed `HumanResearch` guards
  turn and free-discovery state, queues prerequisites, preserves investment
  when confirming an unchanged target, and delegates free advances to the
  existing acquisition/era/bonus hooks. Changing targets explicitly warns about
  resetting science. Four tests bring the full suite to 477 passing tests;
  strict mypy passes for `human_research`. The graphical research smoke opens
  the dialog through mouse input, sets a target, claims a free discovery,
  accounts for first-discovery bonuses and validates game state. Visual review
  caught runaway auto-wrap sizing; the preview now uses a bounded scrolling
  text area and its corrected capture was inspected. Shutdown leaks remain
  in `.tools/human-research-smoke.log`. Research tree artwork, spending controls,
  discovery notifications and the remaining legacy advisor UI are unfinished.

- Typed `hurry_production` ports government-specific paid/forced labor, doubled
  empty-box costs, the half-population limit, rush unhappiness, wonder/disorder
  restrictions and shield-box completion (the item completes in the normal
  production phase). Immutable cost quotes are recomputed before spending.
  The city dialog now offers Hurry Current Production and a cost confirmation;
  human city/turn guards apply, and treasury and city labels refresh afterward.
  Five new tests bring the full suite to 473 passing tests; strict mypy passes
  for hurry production and human city commands. The graphical city smoke checks
  the displayed quote, cancellation, charging the quoted gold and filling the
  shield box before checking production selection. A nested modal conflict was
  fixed by making Hurry a child of the city window; the rerun has no modal error.
  The updated city screenshot was inspected. Shutdown resource leaks remain
  in `.tools/human-city-smoke.log`. Other city controls and migration work remain.

- Double-clicking an owned city now opens a Python production dialog with
  population, stored shields, current production and eligible unit/building/
  Wealth choices. Typed `HumanCities` uses stable city IDs, validates the live
  human turn and ownership, and recomputes eligibility on confirmation before
  changing the exclusive production target. Stored shields are preserved as
  in the legacy setter. Four tests cover choices, stale prerequisites, changed
  ownership/turn, removed cities and stable IDs. The full suite passes 468
  tests; strict mypy passes for `human_cities`. The graphical city smoke opens
  Roma with double-click input, sets Wealth, validates game state and checks
  the map label refresh. Its screenshot exposed low-contrast text; gameplay
  dialogs now share the readable HUD theme, and the rerun capture was checked.
  Logs: `.tools/human-city-smoke.log` (shutdown leaks remain). This is production
  selection only; citizen assignments, building management, hurry production,
  advisors and other legacy city-screen capabilities remain to migrate.

- Human settlers can now found cities from Python gameplay. The Found City
  button opens a naming dialog with the civilization's next available name;
  confirmation trims and validates custom names, revalidates the selected
  settler, turn, location, movement, transport state and founding eligibility,
  then invokes the migrated founding engine and refreshes map labels. Cancel
  and blank names leave the settler intact. A frozen `FoundingRequest` rejects
  stale dialog confirmations. Three new tests bring the suite to 464 passing
  tests; strict mypy passes for `human_units`. The graphical founding smoke
  creates a scenario settler at a legal nearby site, tests dialog opening,
  cancellation, empty-name rejection and successful founding, and validates
  the resulting full game state. Its screenshot was visually inspected.
  Shutdown leaks remain in `.tools/human-founding-smoke.log`. City management,
  additional orders, animation and the rest of the migration remain unfinished.

- Human worker jobs are connected to Python gameplay through an eligible-job
  selector, duration estimates, Start Work, and an active-job progress label.
  Typed `HumanUnits.work` revalidates turn/ownership, movement, transport state,
  prerequisites and supported effects before assignment. Wake cancels work;
  rejected/stale job requests preserve existing progress. Only completion
  effects already migrated are offered; remaining worker effects still need
  implementation. Three new tests verify assignment, completion, cancellation,
  invalid requests and turn gating. The full suite passes 461 tests and strict
  mypy passes for `human_units`. The graphical `human_worker_smoke.gd` passes
  selection, job assignment and cancellation with native mouse events. Its
  fixture creates the actual Rome Worker prototype near the capital because
  the starting scenario has no ready worker on an improvable tile. The job
  selector screenshot was inspected. Runtime shutdown leaks remain reported
  in `.tools/human-worker-smoke.log`.

- Python gameplay now accepts left-click unit selection (repeated clicks cycle
  owned living units on a tile), right-click destination movement, and
  Skip/Fortify/Wake buttons. A typed `HumanUnits` controller validates the live
  human turn, unit ownership, remaining movement, and fortification capability;
  movement uses existing pathfinding/combat and cancels prior work/missions.
  The map highlights the selected unit and the HUD displays HP/movement.
  Buttons and mouse orders are disabled outside human turns or after a fatal
  gameplay error. `human_units_smoke.gd` exercises real Godot mouse dispatch
  for selection, buttons, movement, and Skip, then checks End Turn disables
  orders. Its screenshot was inspected. Four new engine tests bring the full
  suite to 458 passing tests; strict mypy passes for the human/turn controllers.
  Routes now retain destinations and resume each human turn (see the later
  movement-continuation milestone); save-file persistence remains unfinished. Worker/founding and other orders, diplomacy prompts, automatic unit
  cycling, animation playback, and broader gameplay UI remain unfinished.
  Shutdown leaks remain in `.tools/human-units-smoke.log`.

- Python unit drawing now includes segmented health bars with damage colors,
  fortification outlines, the original movement LED atlas, and capped stack
  markers. Typed `unit_indicators` preserves the legacy zoom compensation,
  omits health for noncombat units, limits movement LEDs to human-owned units,
  and conceals stack counts in foreign cities. Indicators draw above sprites
  and beneath fog. The graphical map smoke passed and its Rome screenshot was
  inspected; four new tests cover health, zoom, movement states, noncombat
  units, and stack privacy. The full suite passes 454 tests and strict mypy
  passes for the new module. Shutdown leaks remain reported in
  `.tools/unit-indicators-smoke.log`. Unit input/orders and animation playback
  remain next; the game migration is not complete.

- The Python map now draws unit sprites with civilization-colored clothing,
  original FLC crop placement, zoom, and wrapped copies. Typed `unit_render`
  chooses one living unit per actively visible stack, prioritizes an explicit
  selection or the strongest defender, and hides unselected transported cargo.
  Known-but-inactive tiles do not disclose units. The city-label owner lookup
  now uses stable city IDs rather than list positions. The graphical map smoke
  test asserts units are drawn; its Rome capture was visually inspected and
  shows red Roman soldiers correctly placed on cities and open tiles.
  Four rendering tests bring the full suite to 450 passing tests; strict mypy
  passes for `unit_render`. This currently draws DEFAULT frame zero facing SE;
  animation playback, unit selection/orders UI,
  and combat effects remain unfinished. Runtime resource leaks remain visible
  in `.tools/unit-map-smoke.log`. The standard-Godot gameplay smoke also
  completed a full scenario round with unit rendering enabled and restored
  human control (`.tools/unit-gameplay-smoke.log`).

- Typed `unit_media` ports PediaIcons art selection (including era and slave
  variations), case-insensitive animation INI lookup, DEFAULT action fallback,
  mod-aware path resolution, cached FLC loading, and base/clothing RGBA layers
  with the legacy shading palette and shadow rules. Godot's `load_unit_frame`
  creates and caches both textures and exposes original-canvas crop offsets;
  `clear_textures` resets animation and texture caches together. All 35 Rise
  of Rome unit prototypes resolve and decode their default animations.
  `unit_media_smoke.gd` passes on standard Godot, including native texture
  dimensions/data and cache invalidation. The full suite passes 446 tests;
  strict mypy passes for `flic` and `unit_media`. Shutdown resource leaks
  remain in `.tools/unit-media-smoke.log`. Map drawing and animation control
  still need integration; this milestone does not display units in gameplay.

- Typed `flic` decodes indexed Civ III unit animations: full/raw/black frames,
  byte runs, word deltas, skipped rows, odd last pixels, palette packets,
  directional sequences, and excluded ring frames. It explicitly handles the
  original exporter's uninitialized final palette-size sentinel and rejects
  other truncated/out-of-bounds data. All five original Tank animations decode;
  64 first-direction frames match FFmpeg's indexed output exactly. Five new
  tests pass, the full suite passes 443 tests, and strict mypy passes for this
  module. The decoder retains the final shared palette, matching the legacy
  unit decoder; changing-palette animation playback is not implemented.
  Unit texture loading, civilization tinting, and map integration remain next.

- Scenario confirmation now enters `PythonGame.tscn` rather than the legacy
  C# game scene. Its py4godot host displays the existing Python map and city
  labels, exposes End Turn and panning, advances the resumable controller,
  presents human trade offers, and reports victory/errors. Standard Godot
  headless and graphical tests completed a full real-scenario round and
  restored human control. A graphical end-to-end test passed Load Scenario →
  setup → confirmation → Python gameplay. The HUD screenshot was inspected
  and its text contrast corrected. Unit rendering/commands, city interactions,
  and advisors remain unfinished, so this is not yet a complete playable game.
  Shutdown resource leaks remain visible in all three runtime logs.
- Typed `victory` ports the implemented legacy domination, conquest, and
  time-limit checks, current victory metrics, condition precedence, and
  historical-score tie-breaking. Domination retains the engine's fixed 66%
  limits; scenario flags gate domination/conquest. The round controller emits
  a new victory once after history updates and retains the winner in game state.
  Six tests pass; all 438 tests pass and three affected modules pass strict
  mypy. Real Rise of Rome produced eight statuses and no premature winner;
  Rome had 2% eligible area and 14% population. Cultural, space-race, diplomatic,
  and other unimplemented victory modes, plus victory UI, remain pending.
- Typed `history` records per-player calendar dates, culture, and cumulative
  scores after city updates. Scoring counts explored owned land/coast/sea,
  citizen moods and specialists, and difficulty index. The running average
  preserves legacy float32 rounding and per-turn flooring. Nonbarbarian history
  initializes with game state; finished games stop recording. Power repeats
  its previous value (initially 100), and victory points remain zero, matching
  legacy placeholders. Six tests pass; all 432 tests pass and three affected
  modules pass strict mypy. A real Rise of Rome round recorded eight histories;
  Rome's first record was date -345, score 1004, culture 1573, and state validation
  passed. Victory checks and history report UI remain unfinished.
- Typed `turn_controller.TurnController` sequences human, civilization AI,
  barbarian, and economic phases, yielding typed events between players.
  Human turn tokens reject duplicate/stale end-turn commands; human trade
  offers suspend and resume the same AI phase. First-turn skips and defeated
  human control are preserved. Six integration tests pass; all 426 tests pass
  and the module passes strict mypy. A real Rise of Rome round emitted nine
  phase events, passed state validation with 253 units and 77 cities, and
  restored human control. History now runs through the economic phase. This
  controller now runs the implemented victory checks but does not yet serialize
  its plans. The new gameplay scene now hosts this controller.
- Civilization AI now attempts trading on the legacy 25% schedule before
  movement. AI-to-AI deals execute immediately; `AITradePause` suspends human
  offers, and `respond_to_trade` resumes the retained recipient cursor and RNG
  without repeating strategy or research. Pending offers block new AI turns
  and movement; stale acceptance is rejected before mutation and still permits
  rejection. Six new tests cover acceptance/rejection, automatic exchanges,
  retry/turn guards, and scheduling. All 420 tests pass and strict mypy passes.
  The gameplay/diplomacy UI still needs to present and answer these pauses.
- Typed `trading` adds immutable technology/gold/peace offers, player-specific
  valuations, pre-mutation validation of both sides, and agreed-deal execution
  through the existing research and diplomacy paths. Greedy AI technology
  negotiation returns proposals without applying them and corrects the legacy
  removal of the wrong technology while pruning an offer. Six tests cover
  exchange, research progress, stale/invalid offers, peace, proposal valuation,
  and contact/war restrictions; all 414 tests pass and strict mypy passes.
  Real Rise of Rome data produced no eligible initial AI-to-AI trades and
  remained valid. AI trade scheduling and resumption are now connected above;
  the human-offer UI remains pending.
- Typed `strategic_ai` adds expansion/exploration/war weights, weighted ordering,
  shared-border and military-strength opponent scoring, expansion-pressure war
  declarations, periodic reassessment, and waking fortified units. The player
  stores priorities and the countdown; the AI controller retains the latest
  update including any declaration. Defeated/inactive civilizations and locked
  allies are excluded from new-war candidates. Negative/zero weights no longer
  produce duplicate fallback priorities. Six new tests pass; all 408 tests pass
  and three affected modules pass strict mypy. A real Rise of Rome AI turn passed
  validation with priorities and a review countdown of 19. Unused legacy
  production-preference hooks have not been connected to production.
- Typed `economic_ai` ports the AI luxury cap, unhappy-city threshold,
  food-aware citizen reassignment with entertainer fallback, and tolerable
  treasury-deficit policy. Reassignment retains resident nationalities rather
  than reproducing the legacy nationality reset. `CivilizationAI.play_turn`
  now chooses research, executes movement, and adjusts sliders. Five new tests
  pass; all 402 tests pass and both modules pass strict mypy. A real Rise of
  Rome AI turn processed 13 units, selected 80% science/20% tax/0% luxury,
  and passed state validation. Trade and strategic-priority phases remain pending.
- Typed `civilization_ai.CivilizationAI` now schedules the migrated unit
  behaviors, preserves unfinished plans, wakes possible escorts, clears nearby
  camps, protects lone city defenders, and ends each movement phase once.
  Settler/worker roles use capabilities; the intended combat/settler/worker
  ordering now actually runs. A no-progress guard prevents stuck plans looping.
  Five integration tests pass; all 397 tests pass and strict mypy passes.
  A real Rise of Rome civilization processed 13 units and 11 moves with state
  validation passing. Two subsequent full scenario rounds processed 214 and
  123 AI units, including barbarian and economic phases, and passed validation
  after each round; the second finished with 261 units and 82 cities.
  Trading and strategic-priority reevaluation,
  save serialization of plans, and gameplay UI/controller wiring remain pending.
- Typed `worker_ai` ports worked-tile/resource priorities, distance/yield ordering,
  and all shipped Lua improvement scores (including despotism heuristics,
  known-resource road bonuses, and one-time forest clearing). Workers start
  real jobs at destinations and improve intermediate tiles before continuing,
  allowing road connections to emerge along routes. Six new tests pass; all
  392 tests pass and the module passes strict mypy. Three real Rise of Rome
  workers selected mine/road plans and state validation passed. These actions
  still need scheduling by the civilization AI dispatcher.
- Typed `settler_ai` executes existing settler missions: first-city founding,
  civilization city-name cycling, waiting for escorts, movement, and exclusion
  and retargeting of unreachable destinations. Colocated same-owner land
  defenders can become escorts; escorts run settlers first, catch up, and spend
  remaining movement. Founding/removal detaches reciprocal escort links.
  The legacy surplus-settler fallback removes the unit; actual population
  joining remains unimplemented. Six new tests pass; all 386 tests pass and
  both affected modules pass strict mypy. Civilization AI dispatch is still
  required to schedule these actions.
- Typed `defender_ai` ports at-risk city scoring, garrison counts, distance and
  existing-assignment penalties, forced defensive assignments, and incremental
  routing followed by fortification. Non-land defenders stay in place. Lost
  cities and blocked routes retire assignments; unit removal clears them.
  Six new tests pass; all 380 tests pass and three affected modules pass strict
  mypy. Ten real Rise of Rome AI units received defense plans with state
  validation passing. The civilization AI dispatcher still needs to select
  and run these plans during its movement phase.
- Typed `explorer_ai` ports frontier scoring, city/unit distance penalties,
  separation from other exploration targets, reachable-route selection, and
  incremental movement. Per-unit reservations release on revelation, route
  failure, or death. Typed `barbarian_ai` connects exploration and combat to
  activity-dependent decisions, sight-based waking, lone-camp defense, and a
  movement phase that marks itself finished and rejects duplicate calls.
  Ten new tests pass; all 374 tests pass and four affected modules pass strict
  mypy. This phase is callable by the future controller; the gameplay UI and
  normal civilization AI movement controller are still unfinished.
- Typed `combat_ai` ports shared offensive target scoring, reachable-target
  selection, and incremental movement/combat execution. It scores territorial
  and adjacent threats, prioritizes unguarded cities, restricts barbarian targets
  to four tiles, and reassesses targets near enemies. Exhausted routes persist;
  stale, blocked, and combat-completed routes retire. Mixed stacks check all
  hostile occupants; tied scores use deterministic map order. Seven regression
  tests pass, all 364 tests passed at that milestone, and the module passes
  strict mypy. Barbarian strategy selection now calls this planner; the full
  civilization AI movement controller still needs wiring.
- Typed `barbarian_spawning` reinforces existing camps before the round counter
  advances. It preserves activity rates, random camp sampling, coastal ship
  selection, the implemented 25% advanced-unit chance, two-HP experience, and
  clockwise placement through the first two rings while excluding lakes and
  foreign-occupied coast. The round report includes actually created units.
  Five regression tests pass; all 357 tests pass and the three affected modules
  pass strict mypy. Activity defaults to roaming, matching legacy BIQ setup;
  save-import activity restoration and new-camp generation are not implemented
  by this phase. Barbarian movement AI is now provided separately above.
- Typed `starting_bonus` grants difficulty-based first-round AI reinforcements
  for players with exactly one city. Configured starting units and the strongest
  trainable defenders/attackers use the shared city unit creation path, including
  veteran-building effects and stable IDs. The economic controller invokes this
  before moods and treasury and includes the new IDs in its round report.
  Four focused tests pass; the full suite passes 352 tests, and both affected
  production modules pass strict mypy. Building-generated units remain separate
  unfinished work.
- Typed `calendar` replaces time-scale conversion and Lua date formatting. The
  GAME importer reads start month/week and all seven turn intervals; economic
  rounds now derive their year from this calendar unless explicitly overridden.
  Year, month, week, day, and hour displays use integer rollover, avoiding legacy
  month-zero/fractional-year bugs. Exact turn/date inversion and one-unit-per-turn
  continuation work beyond the old fixed padding. Five regression tests pass,
  affected modules pass strict mypy, and real Rise of Rome data advances from
  350 BC to 345 BC on turn one. UI date labels still require controller wiring.
- Typed `turn_phases` connects movement-end worker contributions to the economic
  round: hurry penalties/moods, treasury, research, city culture, growth, production
  and next-target selection, then unit reset. Duplicate movement-end calls are
  rejected, and active movement phases must finish before economic processing.
  Starved empty cities use lifecycle destruction. Four integration tests pass,
  affected modules pass strict mypy, and a real Rise of Rome round processed nine
  players, produced one unit, and left all 77 cities in valid state. The caller
  still supplies the calendar year; AI movement, spawns, history, victory, and
  gameplay-controller integration are not yet part of this coordinator.
- Typed `treasury` settles player income before production, removes randomly
  selected excess units on insolvency, then shifts science and luxury spending
  to taxes. Removal grants no disband shields. Pre-cut science is returned for
  the research phase, which accepts that snapshot without double counting and
  still checks current science for completion eligibility. Last gold-per-turn is
  stored. Unpayable maintenance remains an explicit legacy error. Five regression
  tests pass and affected modules pass strict mypy. Research road-tech callbacks
  also normalize spaced BIQ worker order names. Full turn coordination remains
  pending, along with trade payments and alternative insolvency policies.
- Typed `worker_jobs` now assigns supported jobs, tracks per-worker shared
  progress, estimates completion turns, and completes roads/rails, mines,
  irrigation, fortresses/barricades, and forest/wetland clearing. Completion
  resets cooperating workers, refreshes visible overlays, and connects city
  transport networks. Forest clearing tracks one-time rewards and caps shields
  at the receiving production cost, excluding wonders. Movement/removal clears
  worker assignments. Five regression tests pass and affected modules pass strict
  mypy. Planting, damage cleanup, and installation completion effects explicitly
  reject assignment until migrated; automation and turn-loop wiring remain pending.
- Typed `worker_rules` implements worker order eligibility, technology/resource
  prerequisites, road/rail and fortress/barricade upgrades, mine/irrigation
  replacement, irrigation chains through cities, foliage clearing, job costs,
  and captive/trait/government/technology work rates. Shipped ruleset gaps for
  planting, clearing damage, and installations remain explicit. Actual BIQ order
  strings contain spaces (for example "Build Road"); city-road lookup now
  normalizes these names, fixing scenario road connection callbacks. Six new
  regression tests pass and affected modules pass strict mypy. Worker assignment,
  shared progress, completion effects, and automated execution remain pending.
- Typed `city_founding` connects settlers to legal placement checks, stable city
  allocation, first-city palace, population, foliage/improvement clearing, road
  connection, ownership, citizen assignment, production AI, moods, and settler
  consumption. Existing worked tiles are released when they become city centers.
  City destruction now also runs the previously missing tile callback: clear
  terrain/improvements and leave ruins. Five regression tests pass and affected
  modules pass strict mypy. A real Rise of Rome settler founded city 77, bringing
  the scenario to 78 cities; full game-state validation passed. Founding UI and
  automated settler execution are still pending.
- Typed `diplomacy_actions` implements explicit war declarations, mutual contact,
  sneak-attack detection, broken-passage penalties, contact refusal, and agreed
  peace. Locked allies cannot declare war and locked enemies cannot sign peace.
  Bilateral passage grants now feed movement costs and are cleared on war along
  with mutual protection. Five new regression tests pass and affected modules
  pass strict mypy. The legacy absolute-turn halving for aggressor refusal is
  preserved. Mutual-protection war propagation, negotiation, agreement expiry,
  strategic priority resets, and diplomacy UI wiring remain pending.
- `move_unit` and `follow_path` now accept an injected RNG to resolve hostile
  movement through the typed combat engine. Battles charge one movement point;
  winners additionally pay terrain cost when advancing, including with exhausted
  movement. Remaining defenders stop advance, attacker death/retreat is reported,
  and routes cancel after battle. City entry invokes destruction or barbarian
  raids. Without an RNG the API still returns a nonmutating interaction request.
  Six integration tests pass, including state validation after victory, death,
  city destruction, and raids. Strict mypy passes for movement and combat.
  War declarations, UI events/animations, and controller wiring remain pending.
- Typed `city_lifecycle` implements city destruction, owner-garrison removal,
  border/assignment refresh, city-or-settler elimination, and capital relocation
  using nationality, garrison, and nearby-city scoring. The palace moves without
  duplicating an existing building. City IDs remain stable across destruction;
  validation uses IDs rather than list offsets. Barbarian raids replace the Lua
  quarter-treasury rule, clamp negative treasuries to zero loot, and consume the
  raider without destroying the city. Six regression tests pass; affected modules
  pass strict mypy. Destroying Roma in an isolated Rise of Rome state left 76
  valid cities and relocated the capital. Combat entry/UI wiring remains pending.
- Typed `combat` resolves adjacent hostile battles using an injected RNG, with
  strongest eligible defensive bombard, per-round HP loss, speed/experience
  retreat chances, rank promotion (including militaristic/barbarian modifiers),
  and lifecycle casualty removal. Defender retreat is reported only when the
  move actually succeeds; exhausted or blocked retreat no longer falsely reports
  success. Seven deterministic regression tests pass, and the module passes
  strict mypy. Moving into the defeated tile, combat movement charges, city
  capture/destruction, UI events, and animation integration remain pending.
- Typed `combat_strength` implements all six attack/defense/bombard roles,
  additive fortification/terrain/holdings/river/city/building bonuses, and
  matching-domain defender selection. Hostile defenders take precedence, then
  defense times remaining HP; ties retain unit order. Barricades replace fortress
  bonuses. Town-only walls and legacy obsolete-building defense behavior are
  preserved. Improvement bonuses default to the shipped ruleset (50%/100%) and
  remain explicit inputs until configurable improvement loading is ported.
  Five regression tests pass and the module passes strict mypy. The typed combat
  resolver now consumes these strengths; movement integration remains pending.
- Typed `unit_lifecycle` now removes units, clears escort/transport references,
  refreshes sight, and implements the existing city-or-settler survival rule.
  Elimination removes remaining units and diplomatic contacts/relationships.
  Removing a transport also removes its cargo, avoiding the legacy dangling
  passenger references. Regicide and other special defeat rules remain pending.
  Unit IDs are stable nonnegative identifiers with a monotonically increasing
  allocator, rather than list indices; production no longer reuses removed IDs.
  State validation checks transport references/cycles/capacity and reciprocal
  escorts. Python replaces the Lua disband reward: floor(base shields * 0.25)
  in an owned city, excluding great wonders and inflows. Six new tests pass;
  affected modules pass strict mypy. UI disband commands are not yet connected.
- Typed `unit_turns` implements per-unit/player movement reset, defensive-bombard
  refresh, skip/rest eligibility, fortify/wake, and healing with Conquests defaults
  (friendly/neutral 1, hostile 0, city 2). Domain-specific repair buildings and
  wonder-granted buildings fully heal eligible units; obsolete buildings do not.
  Foreign-territory healing honors the active building effect, while ships only
  heal in owned cities. Successful movement clears fortification. Seven new tests
  pass and affected modules pass strict mypy. A real Rise of Rome unit reached
  Roma across three movement phases, with state validation after each phase.
  These boundaries are explicit calls, not yet the full city/player turn loop.
- Typed `unit_movement` executes adjacent noncombat steps, consumes movement
  points, carries transport passengers, boards/disembarks land units, updates
  visibility, clears camps with the default 25-gold reward, and establishes
  mutual contact with nearby civilizations. Existing diplomacy is preserved.
  Resumable path execution retains the first blocked/exhausted step. Actual
  entry checks bypass planning fog shortcuts, preventing unknown water or enemy
  occupancy from being treated as free entry. Combat/war/capture requests return
  explicit interaction outcomes and remain unimplemented. Seven regression tests
  pass, strict mypy passes, and a real Rise of Rome unit executed a route step
  before exhausting its movement; the resulting game state validated.
  Animation, UI commands, the complete turn coordinator, and deal lifecycle
  remain pending; unit reset/healing is now available below.
- Typed `pathfinding` now consumes unit-entry rules and calculates terrain, road,
  rail, river/bridge, foreign-border, and water-to-city movement costs. Active
  right-of-passage grants are explicit inputs until deal lifecycle is ported.
  Dijkstra search preserves domain, visibility, continent, and naval land-strip
  restrictions while finding optimal zero-cost rail detours. Paths distinguish
  unreachable targets from already-reached destinations and estimate goto turns.
  Eight regression tests pass; real Rise of Rome routes to Roma, Neapolis, and
  Padua were found and game-state validation passed. Strict mypy passes.
  The typed movement executor consumes these routes; the gameplay UI controller
  is not yet connected.
- Typed `unit_entry` now resolves terrain/domain restrictions, human exploration
  and visibility, friendly transport boarding, civilian encounters, combat, and
  locked-alliance/war-declaration intents. Transport selection respects capacity
  and fills occupied transports first. Mixed-owner stacks use the first foreign
  unit for diplomacy instead of the legacy first-unit lookup, which could select
  a friendly unit. Five tests cover these rules; strict mypy passes for the module.
  These rules now feed the typed movement executor below.
- Standard Godot 4.7.2 starts the production main menu with py4godot 4.7-alpha21.
  `project.godot` has Python autoloads and no .NET feature or assembly sections.
  `scripts/run-godot.sh` defaults to the non-.NET executable.
- Python `GlobalSingleton` and `LogManager` supply settings, portable save paths,
  preferences, logging, media lookup, and JSON audio catalogs.
- `C7/openciv3` holds shared typed modules. The root `openciv3` package also
  exposes these modules to command-line tools and unit tests.
- Python reads the existing JSON texture/audio catalogs directly. The historical
  `GameModes/` directory name is retained for now; no Lua code executes on this path.
- PCX decoding supports scanline padding, crops, palette transparency, Civ III
  shadow indices, pure alpha, and separate alpha images. PNG textures use Godot.
- Python custom menu buttons, checkboxes, texture rectangles, and texture buttons
  replace the C# scripts in the menu/preferences resource closure. The preferences
  sliders use native HSlider behavior; their old C# script only tracked editor
  theme overrides that the preferences scene never assigned.
- Standard-Godot smoke tests check preferences and the scenario dialog. The
  graphical test clicks the menu button through mouse input; screenshots were
  inspected. 348 unit tests pass, and sixty-nine engine-independent modules pass
  strict mypy. The complete game is not yet type-checked or playable in Python.
- A Python map-view scene now renders the real base-terrain sheets from a
  committed `GameState`, using the active classic/standalone JSON catalog and
  scenario media search paths. Typed camera logic handles diamond picking,
  bounded panning, anchored zoom, wrapped virtual copies, and viewport culling.
  Terrain planning preserves the original four-sprite coverage and deduplicates
  repeated draw positions. The graphical map smoke test loads Rise of Rome,
  checks nonblank colored output and river/resource draw counts, exercises
  pan/zoom, and exits successfully.
  The captured Italy coastline was visually inspected. This is a base-layer
  milestone, not the complete map: remaining improvements,
  city interactions and units still need porting. The new Python gameplay
  host uses this map and is now the setup-confirmation target.
- Python river rendering preserves all 16 junction indices, inland endpoints,
  water deltas, and cardinal oasis flags. Missing edge neighbors and wrapped
  junctions are handled. Resource icons use the catalog sheet and rule icon
  indices, with exploration and prerequisite-technology visibility checks.
  Both layers draw after base terrain, with positions/sizes transformed by the
  camera. The combined Rise of Rome image was visually inspected. Terrain
  improvements, cities, units, and gameplay remain unported.
- Python vegetation and relief layers now render forest/jungle, pine variants,
  marsh, hills, mountains, snowy mountains, and volcanoes. Sprite choice preserves
  the legacy 32-bit hash, per-layer salts, tile IDs, neighboring flatland rules,
  mixed marsh atlas, dominant vegetation, and symmetric virtual hill connections.
  Hash outputs are checked against the existing C# characterization values.
  Forest/marsh/relief ordering and vertical offsets match the original layers.
  The graphical smoke test and inspected Rome screenshot exercise the combined
  terrain, river, vegetation, relief, and resource rendering path.
- Python roads, railroads, irrigation, and mines now draw between terrain
  features and resources. Direction masks, road-to-rail branches, the extra
  railroad variation row, irrigation ground variants, and draw order match
  the original atlas rules. Snapshot-based connectivity preserves last-seen
  improvements rather than leaking changes outside current sight. City network
  propagation terminates even for adjacent cities, and city rail connections
  require the controlling player's railroad technology. Tests cover all 256
  road masks, railroad variants, layer ordering, and stale visibility; the
  graphical Rome capture confirms roads, fields, and mines. Fortresses,
  barricades, barbarian camps, ruins, pollution, and craters are also rendered,
  preserving damage connection masks, deterministic isolated variants, upgrade
  precedence, and layer order. Ruins have a last-seen snapshot and render at
  their native 167x95 size. A separate in-memory graphical fixture exercises all
  six added overlay types without changing the scenario file. Goody huts,
  airfields, radar towers, outposts, and other unimplemented markers still need
  auditing; this does not imply complete overlay/gameplay support.
- Python fog rendering now uses the original 9x9 alpha atlas, combining four
  neighboring tiles' unexplored/explored/active states at each intersection.
  Fully active intersections skip drawing. Wrapped copies, absent edge tiles,
  and an optional known target highlight are covered; city-screen callers can
  supply a workable-tile active set when that screen is ported. Unit tests cover
  all 81 atlas states. The graphical test checks that removing active sight
  dims the rendered image while preserving explored terrain, restores sight,
  and inspects the natural unexplored boundary. BIQ map-reveal
  flags and per-tile FogOfWar markers now initialize exploration for every player,
  including last-seen improvements and ruins, without granting active sight.
  Rise of Rome starts with 3,679 pre-revealed tiles and Age of Discovery with 578;
  Napoleonic Europe and WWII reveal all 3,640 and 8,160 tiles respectively. All
  twelve valid local fixed maps initialize; the Godot setup smoke test checks
  the Rise of Rome reveal set after commit. Gameplay-driven updates remain
  unported.
- Python cultural borders now use initialized city ownership, suppress internal
  boundaries between cities of the same civilization, and preserve hill-edge
  variants, offsets, and fog ordering. Two-pass player-color assignment falls
  back to secondary colors when possible. Border templates are recolored and
  cached from the active catalog, including standalone hex colors and flat
  templates. Unit tests cover ownership boundaries, wrapping, color collisions,
  and alpha-preserving recoloring. The Godot smoke checks border draw counts and
  verifies that Rome's template marker color is replaced; its screenshot was
  inspected. Dynamic ownership changes and border knowledge during play remain
  unported, as do cities, units, and the game controller.
- Python city sprites now use population thresholds, owner era, scenario walls,
  and effective wall buildings (including active wonder grants). Larger cities
  suppress town walls. Native 166x95 sprites are centered, repeated across map
  wrapping, hidden on unknown tiles, and drawn above borders and below fog.
  Tests cover thresholds, building/wonder walls and obsolescence, exploration,
  and wrapped copies. The graphical smoke loads all sixteen classic era/size/
  wall atlas combinations and checks city draw counts; Rome's map was inspected.
  The catalog's existing single city style is preserved (culture-specific art
  was already a legacy TODO). Disorder animations, city interaction,
  and gameplay-driven city updates remain unported.
- Typed city economy helpers now sum center/worked-tile yields with hydrology
  and effective buildings, calculate food consumption and 20/40/60 food boxes,
  and reproduce growth/starvation/stagnation estimates. Corruption rounding,
  its minimum useful yield, disabled production, and production turn rounding
  are ported as explicit-input helpers. Tests cover rounding boundaries and
  specialist/unworked residents. Food totals were evaluated for every city in
  Rise of Rome, Age of Discovery, and WWII. Per-city corruption and shield costs are now available to the estimate helpers;
  citizen disorder calculation and turn processing remain
  unported. Production helpers accept an explicit disorder override.
- Selected WSIZ metadata now supplies optimal city count and research scaling,
  with WCHR index validation. Production costs preserve human/AI difficulty,
  unit truncation, building cost units, one-time trait discounts, and palace
  scaling. Distance/rank corruption preserves stable city ordering, capital
  fallback, forbidden-palace effects, communal government, building reductions,
  and caps. Like the original implementation it assumes no capital trade-network
  connection and omits the commercial-trait adjustment. Production estimates
  combine corruption, anarchy/disorder overrides, shields, costs, and timing.
  All twelve valid fixed-map scenarios passed city production calculation;
  unit tests cover formulas, limits, and invalid missing world-size metadata.
  These calculations now supply city labels; citizen mood/disorder state is
  initialized, with turn integration still pending.
- Python city labels display population, name/growth, production/turns, capital
  stars, civilization colors, and starvation text color. Labels use typed
  economy calculations and draw below fog with city sprites, including wrapped
  copies and zoom. Font resources are scene-owned. Explicit refresh recomputes
  label content when state changes; turn-loop wiring remains unported. The
  graphical smoke checks Roma's `Roma : 7` / `Worker : 1` label and its rendered
  layout was inspected. Tests cover stalled/starving/no-production formatting
  and recomputation from changed city state. No city interaction is connected.
- Python city commerce now applies corruption, splits science/luxury/taxes
  with the original rounding priority, applies local nonobsolete building
  multipliers, and adds citizen-type outputs afterward. Specialists retain
  output during anarchy/disorder; happiness previews can ignore disorder.
  Raw building maintenance is ported, retaining the legacy treatment of
  obsolete buildings. Tests cover slider conservation, bonus stacking,
  obsolescence, specialists, and anarchy/disorder. Every city in Rise of Rome,
  Age of Discovery, and WWII was evaluated. Custom inflow conversions, trade,
  treasury updates and finance UI remain unported.
- Typed citizen moods and explicit city disorder state are now represented.
  Mood calculation preserves difficulty-born content citizens, building and
  same-continent empire effects, military police, luxury spending, marketplace
  bonuses, hurry penalties, ordered happiness transitions, and specialist
  exclusion. Luxury resource count defaults to a fresh road-network lookup;
  batch callers can supply counts from a shared snapshot. Callers
  explicitly choose whether unhappiness enters disorder. Production, commerce,
  and label calculations now respect stored disorder. Tests exercise mood
  transitions, specialists, buildings, obsolescence, hurry penalties, and
  entry/recovery; the standard-Godot scenario smoke remains passing. Scenario
  initialization now calculates moods with shared corruption, hydrology, and
  trade-network snapshots after citizen allocation. Starting unhappiness does
  not enter disorder, matching the legacy setup path. The shared batch update
  also supports explicit disorder entry; turn-driven calls remain unported.
- Typed city growth now accumulates/caps food, removes the last resident on
  starvation, enforces freshwater/aqueduct/hospital growth limits, assigns new
  citizens, and retains half the old food box with a granary. Effective building
  grants count; obsolete growth-limit buildings do not, while obsolete granaries
  retain the legacy effect. Blocked growth keeps a full box. New residents keep
  their initial mood until the next mood phase. Tests cover assignments, food
  retention, growth limits, starvation, and blocked growth. This remains a callable
  phase: the end-turn coordinator is not wired. Legacy
  starvation can remove the final resident; city destruction/defeat handling is
  still pending.
- Typed settler missions now store build/join goals, destinations, excluded sites,
  and escort IDs. Planning preserves failed destinations, chooses the first
  city's current location or scores later sites, and records a join goal when no
  site exists. Same-owner land defenders can be linked as escorts, with reciprocal
  cleanup on cancellation/removal. Production selection derives reservations and
  unescorted-settler status from these missions unless explicitly overridden.
  Tests cover initial plans, no-site fallback, owner-filtered reservations,
  reciprocal cleanup, and invalid escorts. Mission movement, city founding,
  joining, and automatic assignment remain unported.
- Production selection now combines legal unit/building options, actual scored
  settlement opportunities, unit/building scoring, and Wealth into a randomized
  choice. The caller supplies persistent RNG and explicit mission/role inputs;
  no fake unit is created while scoring. Selection is read-only and returns an
  applicable typed choice. Tests cover seeded repeatability, preserving city
  state/shields, legal target choice, and Wealth fallback/economy preference.
  Automatic invocation still awaits mission-state and turn-controller wiring.
- Typed per-city culture updates accumulate current-owner culture and base
  building history, including age multipliers and virtual wonder grants in the
  city total. Border-level changes recalculate ownership, release/reassign
  foreign worked tiles, and refresh visibility. Fresh trade-network snapshots
  then count newly acquired resources. Call culture before growth. Tests cover
  old-owner culture retention, building history, virtual grants, no-expansion
  stability, and expansion exposing a connected luxury. Custom culture inflows,
  popup notifications, and turn-loop invocation remain pending.
- City production state now supports a building target alongside unit and Wealth
  targets, with switching helpers that clear the previous target and preserve
  stored shields. Validation rejects conflicting targets and invalid indices.
  Production calculations apply existing trait/difficulty/palace cost modifiers,
  stored shields, and disorder; city labels show the building and completion
  estimate. Tests cover costs, switching, labels, invalid targets, and disorder.
  Low-level city setters do not enforce eligibility; the new validated building
  selector does. Production chooser UI and production-turn integration remain
  pending.
- Building eligibility now checks technology, obsolescence, government, local
  and empire prerequisites, resources/network access, local resource radius,
  armies, great/small wonder uniqueness, spaceship prerequisites, and capital
  restrictions. Built-in Lua predicates for coasts, rivers, freshwater, city-size
  limits, walls, and Forbidden Palace/Secret Police HQ requirements are ported.
  Untracked elite-ship/victorious-army requirements remain unavailable, matching
  legacy behavior. Tests cover rejected selection preserving the old target,
  technology/obsolescence, wonder competition, prerequisites, resource access,
  and location/size restrictions. Custom JSON behavior registration remains
  pending; the legacy Lua files have not been removed.
- Unit production eligibility now checks civilization availability, positive
  shield cost, army exclusion, required technology/resources, and adjacent water
  for naval units (including lakes, matching legacy behavior). BIQ upgrade chains
  skip civilization-ineligible intermediates and include unique-unit sibling
  branches for obsolescence. The optional lesser-unit-production rule bypasses
  obsolescence. Cyclic/bad chains raise errors instead of hanging. Tests cover
  requirements, naval placement, upgrades, sibling replacements, and cycles.
  Validated unit selection is available; production chooser UI remains pending.
- Unit production now accumulates shields, caps a population-blocked box,
  consumes population only when at least one resident remains, discards overflow,
  and creates the completed unit at its city. Unit creation initializes identity,
  ownership/nationality, movement, regular experience, and visibility. Effective
  veteran buildings promote the matching domain, including legacy stacking and
  obsolete-building behavior, capped at the highest rank. Hit points use imported
  experience and prototype bonuses rather than the legacy hardcoded three.
  Tests cover completion, population gating, rank/domain effects, and disorder.
  The callable unit phase returns a completion for the future controller; it
  does not yet choose the next target or emit UI events. The production-turn
  coordinator remains pending.
- Building completion now accumulates shields, records owner and actual game
  year (replacing the legacy placeholder year), discards overflow, and clears the
  completed target for the future chooser. Great wonders enter the global built
  set and redirect rival cities to their most expensive legal target, retaining
  stored shields; Wealth is the fallback if no unit/building is legal. Duplicate
  construction is prevented. Tests cover completion metadata, wonder races,
  fallback, duplicates, and disorder. AI next-target selection, notifications,
  and a complete production-turn coordinator still need wiring.
- The building branch of production AI scoring is ported: growth-limit needs,
  marketplace luxuries, walls/war, corruption, unhappy citizens/entertainers,
  border culture, barracks, production time, maintenance, and weak-economy
  penalties. It requires explicit expansion status from future settler planning.
  Tests cover peace/expansion/economy adjustments, wartime walls, happiness,
  culture, and capital corruption exclusions. Unit-role/settler planning inputs,
  randomized final choice, and automatic next-target wiring remain pending.
- Unit production scoring now covers relative attack/defense, war, production
  time, population, guards/escorts, support costs, expansion opportunities,
  worker needs, and capital trade access. Naval scoring requires ocean access
  and an explorer assignment, preserving the current legacy AI restriction.
  Settler opportunities, escort state, explorer assignment, and worker types
  remain explicit inputs until the relevant planners are ported. Zero combat
  maxima contribute zero rather than producing the legacy NaN. Tests cover war,
  guards, settlement availability, workers, naval restrictions, and zero maxima.
- Settlement-location scoring is now typed Python: known same-continent sites,
  terrain permissions, barbarian camps, city spacing, explicit reserved/failed
  destinations, weighted workable yields/resources, hills/water/defense bonuses,
  distance penalties, and the positive-score floor. A greedy open-site counter
  supplies the legacy production-planning count without mutating the score map.
  Tests cover spacing, reservations, exclusions, visibility, terrain, continents,
  camps, distance floors, and counting. As in legacy planning, candidates are not
  path-tested and surrounding unknown tiles still contribute yields. Settler
  mission state must supply reservations; movement and planner integration are
  still pending.
- Typed player accounting aggregates city taxes, specialist income, research,
  luxury spending, corruption, maintenance, unit support, and treasury interest.
  Support preserves settlement-size tiers, AI difficulty bonuses, captive
  exemptions, and the all-units-free government sentinel. Interest uses the
  legacy default rate/cap, exposed as arguments. Cityless players have no flows.
  Tests cover support boundaries, nonnegative cost, tax separation, interest
  truncation/caps, and net income. Custom production inflows, diplomatic payments,
  bankruptcy resolution, and actual per-turn treasury mutation remain unported;
  these accounting results do not yet constitute a finance turn implementation.
- The built-in Wealth Lua calculation has a typed Python replacement, connected
  to city commerce, player net income, and city labels. Cities can select a typed
  Wealth inflow instead of a unit; simultaneous targets are rejected. Useful
  shields use the BIQ conversion ratio and known-technology doubling. The port
  preserves the minimum one gold and ties-to-even integer conversion performed
  by [MoonSharp's numeric bridge](https://github.com/moonsharp-devs/moonsharp/blob/master/src/MoonSharp.Interpreter/Interop/Converters/NumericConversions.cs).
  Tests cover rounding, technology effects, disorder, treasury accounting, and
  labels. Lua remains as reference and for the legacy runtime. Custom inflow
  registration, JSON behavior mapping, and the production-selection UI still
  need migration; this does not remove the project's remaining Lua dependency.
- Typed research now handles available technologies (prerequisites, era, stable
  cost ordering), validated selection with progress reset, remaining cost, and
  science-income-based turn estimates. Costs include world-size/difficulty
  modifiers, diplomatic-contact knowledge discounts, active-target beakers, and
  single-precision intermediate rounding matching C#. Excluded scenario slots
  do not count as living civilizations. Player state now holds the active target,
  accumulated beakers, elapsed research turns, and defeat flag. Tests cover
  eligibility, invalid selection preserving progress, contact discounts, AI cost,
  progress clamping, research turn limits, and zero income. A callable research
  phase now accumulates science and completes discoveries at the min/max limits.
  Acquisition preserves unrelated research, resets completed research, awards
  the first-discovery free advance, advances eras after mandatory technologies,
  and updates city roads and visible overlay snapshots for relevant advances.
  Free-advance claiming retains the legacy era restriction and prerequisite
  bypass. Tests cover completion, bonus uniqueness, era advancement, and road
  discovery. Research queues now support fresh/append selection, shared
  prerequisite deduplication, acquired-tech removal, and explicit queue-head
  activation. Appending preserves active progress. Acquisition can start the
  next queued item; normal completion waits for the player/AI selection flow.
  Dependency-first traversal avoids the legacy reversed-list ordering problem
  for shared prerequisites and rejects cycles/bad indices before changing state.
  Tests cover queue lifecycle and malformed graphs; all 33 Rise of Rome targets
  were checked for prerequisite ordering. AI research selection now spends free
  advances and chooses the cheapest available technology, preserving active
  progress and using valid queued targets first. Discovery starts the next AI
  target immediately. Batch trade acquisition validates all IDs before mutation
  and grants the full batch before AI bonus spending. A blocked queue head falls
  back to available research instead of looping. Tests cover these transitions,
  exhausted choices, and retained unspendable bonuses. Turn-loop calls and
  research UI remain unported; defeat handling must update the new flag when
  implemented.
- Typed trade-network snapshots now flood-fill roads/railroads from cities,
  count only owned resource deposits, filter resources by current technology,
  count distinct luxury types, and answer tile access/capital connectivity.
  This preserves the legacy first-owned-city capital reference and traversal
  through foreign roads. Snapshots must be rebuilt after map/ownership changes.
  Tests cover duplicate deposits, technology discovery, disconnected roads,
  foreign/unowned resources, wrapping, and mood integration. A real Rise of
  Rome run evaluated resources and moods for all 77 cities; 56 had connected
  luxuries. These figures are port output, not a comparison against C# execution.
  Harbor/airport trade and hostile-border restrictions remain legacy TODOs.
  City-center road/rail connections are initialized before citizen allocation
  and visibility. The reusable connection helper respects worker-job technology
  prerequisites and city order, and can be called after technology discovery or
  founding; those gameplay events are not yet wired. It updates a separate game
  map, preserving the imported scenario. Tests cover isolated cities, road/rail
  prerequisites, missing jobs, repeated updates, city trade connectivity, and
  initialization visibility snapshots. Full founding behavior, including clearing
  vegetation and non-road improvements, remains unported.
- Scenario setup now uses py4godot and a typed Python draft. The production
  file-selected signal imports the real Rise of Rome BIQ, displays four playable
  civilizations and eight difficulty levels, and loads the selected portrait.
  Tests verify exclusive selection, cancel/reset, and committing Persia/Monarch.
- Typed BIQ models retain civilization, player-slot, difficulty, map, city, unit,
  and starting-location data. Rise of Rome imports 9,800 tiles, 77 cities, and
  234 units. The local corpus contains 19 scenarios: 18 import successfully;
  Sengoku is rejected because SLOC[0] has invalid staggered coordinates (52, 19).
  This is a source-data validation issue, not a corrected/playable scenario.
- Each scenario includes typed technology, resource, and terrain rules, with
  per-section fallback to defaults. These preserve prerequisite IDs, technology
  effect flags, resource categories/yields, terrain permissions, and landmark
  rules. These rule sections decode in all 19 local scenario files (including
  Sengoku, whose separate placement validation still fails).
- Typed unit prototypes now preserve combat/movement/production stats, ability
  and AI strategy flags, orders, civilization availability, required resources,
  upgrades, terrain movement exceptions, enslavement, and variable stealth target
  arrays. All 19 local scenario prototype sections decode, as do the 859 units in
  the Evolution default ruleset. Duplicate names retain distinct prototype IDs.
- Experience levels, citizen specialists, worker jobs, and governments now load
  into the same typed rule catalog. Government parsing preserves the variable
  bribery/resistance matrix, ruler titles, maintenance and support costs,
  worker/science rates, assimilation, and war weariness. These sections decode
  across all 19 local scenarios, including Evolution's 18-government ruleset.
- Building rules preserve costs, dependencies, improvement/wonder flags, free
  buildings, and unit production. Global rules include spaceship quantities,
  culture levels, starting units/treasury, food consumption, road movement,
  research limits, and combat/city modifiers. Both sections decode across all
  19 local scenarios; these are imported data, not implemented gameplay effects.
- Scenario commit initializes mutable Python player state: stable civilization
  indices, exactly one selected human, included/barbarian flags, government, era,
  treasury, technologies, colors, slider rates, first-turn flags, and mutual
  contact from starting-embassy flags. Actual embassy objects and ongoing deal management
  remain separate work. Cancel clears both pending scenario and player state;
  invalid commits return an error without publishing partial player state.
- Scenario diplomacy is attached to `GameState`: alliance names, membership by
  explicit GAME civilization IDs, every locked-war matrix edge, initial peace
  for known contacts, and mutual protection for known allies. Rival alliances
  establish bilateral war/contact even without starting-embassy flags. IDs keep
  identically named alliances distinct; asymmetric and multiple-opponent matrix
  entries are retained. Alliance victory type is imported but not evaluated.
  Twelve valid fixed-map scenarios initialize successfully; the Godot scenario
  smoke test verifies Rise of Rome's two rival alliance pairs. General trades,
  war declarations during play, embassies, and diplomatic AI remain unported.
- For fixed maps, commit also initializes mutable units with stable IDs,
  prototype indices, ownership/nationality, names, positions, experience, hit
  points, movement, and AI strategy. Player-slot/barbarian ownership, king
  substitution, custom starting lists, global starting units, and tile-start
  fallback are covered. Rise of Rome creates 251 units (234 placed plus 17
  starting units). Mapless scenarios await map generation; no placeholder map
  or unit list is created for them. Unit actions and turns remain unimplemented.
- Fixed-map cities now initialize ownership, culture, constructed buildings,
  capitals/walls, production, and default residents. Great-wonder IDs can be
  derived from constructed buildings. Rise of Rome initializes 77 cities and
  242 residents. Worked tiles remain unassigned until cultural ownership and
  citizen allocation are implemented. Invalid placements/building references
  fail before pending state is published; cancel also clears pending cities.
- Typed grid geometry now supports wrapped distances, culture ranks, ordered
  clockwise/counterclockwise rings, and city-radius queries. Cultural claim
  helpers preserve expansion thresholds, ocean limits, distance/projected-culture
  precedence, and north-first counterclockwise tie resolution. Effective culture
  rates are explicit inputs. Initial whole-map ownership now combines natural
  claims and same-owner opposing-edge gap filling at scenario commit. Rise of
  Rome produces 2,154 owned tiles and preserves all 77 city centers. Ownership
  changes during play and the production game loop remain unported.
- Effective-building culture includes active great-wonder grants, continental
  restrictions, obsolescence, and age doubling. Virtual buildings inherit the
  granting wonder's builder/date; constructed buildings suppress matching grants.
  The existing engine's multiple-wonder grant behavior is retained. Culture from
  production inflows remains pending with migration of those production choices.
- Scenario commit computes initial visibility from units and territory, including
  terrain-height blocking, water sightlines, and radar. Knowledge tracks explored,
  currently visible, frontier, and last-seen improvement data; recomputation
  preserves exploration and hidden improvement snapshots. Friendly radar stacks
  extend sight, while enemy radar does not (fixing a legacy TODO). Scenario-wide
  reveal options, save-file fog, render integration, and movement-triggered
  visibility updates still require migration.
- Typed tile yields now implement terrain/resources, resource revelation, bonus
  grassland, improvements/railroads, city-center size/trait bonuses, government
  penalties/trade bonuses, pollution/craters, and water-building modifiers.
  This replaces the calculation logic from Tile_Yield and the related Lua
  modifiers for Python callers and now feeds initial citizen allocation.
  Freshwater/coastal classification and effective city buildings are explicit
  inputs. Legacy Lua callers still exist and must be ported before removing Lua.
- Hydrology classifies lakes of at most 20 tiles, excludes land-strip corner
  connections, and derives cardinal river crossings from diagonal edges. Yield
  calculations no longer mistake cardinal river-connection bits for tile borders.
  Initial citizen allocation reserves worked tiles globally, scores owned
  non-city tiles using the legacy food-aware policy, and uses the first unlocked
  specialist when no tile is available. All 242 Rise of Rome residents receive
  unique worked tiles; Age of Discovery and WWII also exercise specialist fallback.
  Mood management, reassignment during play, and configurable consumption policy
  remain unfinished (initial scoring retains the legacy two-food-per-citizen rule).
- A typed, Godot-independent `GameState` now orchestrates initialization and
  validates selected human identity, entity IDs, worked-tile exclusivity and
  ownership, resident links, and unit visibility. Runtime publishes one pending
  game instead of separate player/unit/city/ownership/visibility lists. Selection
  metadata is snapshotted; repeated initialization creates independent mutable
  entities. All 12 valid fixed-map scenarios pass this initializer; Sengoku still
  fails its known placement check. Mapless scenarios return an explicit error
  until map generation is migrated, rather than publishing partial game state.
- Graphical scenario tests cover repeated menu/setup transitions and explicit
  Python garbage collection. Checkbox styles are scene-owned, selection is
  managed in Python, and Python signal callbacks are retained and disconnected
  on exit. AudioStreamPolyphonic resources are scene-owned, and playback wrappers
  are released before native player teardown. After these fixes, repeated
  headless and graphical runs exit successfully; shutdown leaks still remain.

## Original migration checklist

This checklist records the starting plan. See the current Linux checkpoint above.

1. Finish scenario/new-game setup and the BIQ/save model/importer. The existing
   typed Python scenario models and BLAST decoder are starting points, not complete
   replacements for QueryCiv3 or the C# save model. Verify real scenarios,
   civilization/difficulty/rules choices, and game creation.
2. Port all game state, turn processing, movement, pathfinding, combat, production,
   yields, research, diplomacy, AI, world generation, and save/load behavior.
   Port meaningful engine tests and compare against the existing implementations.
3. Port remaining Godot UI/rendering/input scripts, advisors, game views, map
   layers, animations, and media converters. Migrate the remaining PocketPy
   scripts to py4godot. Verify an actual playable game, not just scene imports.
4. Translate all seven remaining Lua behavior/ruleset files into typed Python,
   including the standalone ruleset modifier. Preserve configurable rules and
   mod behavior; JSON data can remain JSON.
5. Resolve py4godot shutdown resource/texture leaks and verify repeated scene
   transitions, not only a single startup/shutdown.
6. Remove superseded C# and Lua sources, projects/solutions, .NET/MoonSharp
   dependencies, PocketPy, obsolete launch/build/export/CI configuration, and
   old generated binaries. Legacy sources currently remain as migration reference
   and are still needed to understand unported behavior; their presence means
   the full objective remains incomplete.
7. Final audit: search all project source/configuration (excluding downloaded
   tool caches), type-check production Python, run unit/integration tests, and
   exercise game creation, turns, actions, AI, advisors, saves/reloads and media
   modes in standard Godot. The absence of language markers alone is insufficient.

## Original gameplay implementation target

Extend the Python gameplay scene with unit rendering, selection and commands,
then city interactions and advisors. Scenario initialization, economic rounds,
AI turns, history, and implemented legacy victory checks now run through the
Python controller, but the UI does not yet expose the full engine. Test actual
human unit actions and repeated turns in standard Godot. Audit remaining BIQ
sections as the importer is completed. Custom new-game generation, save/load,
additional victory modes, and removal of legacy sources remain unfinished.

## Local evidence

- `.tools/python-terrain-smoke.log`, `.tools/python-terrain.png`
- `.tools/python-fog.png` (explored terrain with active sight removed)
- `.tools/python-overlay-fixture.png` (synthetic overlay placements)
- `.tools/scenario-moods-smoke.log`
- `.tools/scenario-roads-smoke.log`
- `.tools/scenario-initial-moods-smoke.log`
- `.tools/scenario-visibility-smoke.log`
- `.tools/scenario-diplomacy-smoke.log`, `.tools/main-menu-verification.log`
- `.tools/scenario-tests.log`, `.tools/scenario-graphical.log`
- `.tools/scenario-unit-rules-smoke.log`, `.tools/scenario-lifetime-0.log`,
  `.tools/scenario-lifetime-1.log`, `.tools/scenario-lifetime-2.log`
- `.tools/python-scenario-setup.png`
- `.tools/python-runtime-tests.log`
- `.tools/python-only-menu.log`
- `.tools/python-only-graphical.log`
- `.tools/python-main-menu.png`, `.tools/python-preferences.png`,
  `.tools/load-scenario-dialog.png`

Current shutdown reports still include leaked ObjectDB instances, resources, and
texture RIDs. These warnings are retained in the logs and are not test success.

## Legacy Lua interpreter retirement

The typed Python game loads its rules and standalone unit art from JSON.
The deferred C# fixtures read those catalogs directly. The legacy engine
resolves its built-in rules without a scripting runtime, and its ransack
fixture can supply a typed override for the gold formula.
