# Known bugs and limitations — OpenCiv3

This document covers the current OpenCiv3 Python game and its generated native/Rust version. It distinguishes verified
bugs from incomplete coverage; absence of a feature from this file does not imply that it is implemented or tested.

Compiler-specific limitations are documented in py2rust's `KNOWN_BUGS_AND_LIMITATIONS.MD`. Migration lessons are in
py2rust's `LESSONS_LEARNED.md`.

## Linux checkout audit, 2026-12-01

Checked commit `4c6d3d5` with Godot 4.7.2, the installed Python 3.13
environment, and local Civilization III Evolution media.

- The Python console loaded the multiplayer Rise of Rome BIQ as Rome on Monarch
  and completed three autoplay turns. The Python Godot smoke opened **Load
  Scenario**, selected the scenario, and reached the human turn. The same
  graphical run raised unit-rendering exceptions for Garrison and Legionary I
  because those names have no standalone art replacement. A passing scenario
  smoke therefore does not verify that all scenario units draw.
- The offline Rust release build completed using the existing Cargo cache.
  The native graphical Quick Start founded
  Rome and advanced to turn 1. **Load Scenario** opened a file dialog, but
  accepting the same Rise of Rome BIQ reported
  `BIQ resource is absent from the standalone catalog: 4` and left no campaign.
  The native handler switches from the menu to the HUD before attempting import.
- The native menu tries to open several inherited dialogs at once. Godot
  reported conflicting exclusive dialogs, missing Python script loaders, and
  invalid signal connections. The dialog also defaults to an absolute path
  specific to this checkout.
- Both graphical runs reported leaked Godot objects or resources on shutdown.
- The Python BIQ readers interpret raw on-disk masks as compact runtime enums.
  In the installed Evolution rules, Pyramids, Great Library, and Great Wall
  fail the `WONDER` check, the Settler fails the `BUILD_CITY` check, and the
  Worker fails the `BUILD_ROAD` check. The building and unit parser fixture
  tests reproduce the mask mismatch independently.
- The documented root-level Python test command fails to import modules that
  load `GameModes/standalone/unit-art.json` relative to the working directory.
  The same command is used in CI. Its 292 discovered tests reported three
  failures and 811 errors, including subtest errors. Of those errors, 720
  came from a positional-argument fixture calling the new sequence-based
  OpenSimplex API. Running from `C7` resolved the art-catalog import issue
  and discovered 749 tests, with 13 failures and 725 error reports. Failures
  include BIQ flags, city growth and lifecycle, production AI, and transport
  visibility. Mypy reported 33 errors in 30 files, including mirrored Godot
  Python UI files and type/import errors in `civ/interfaces.py` and
  `civ3_console/native_api.py`.

## Python improvements after the audit

- BIQ unit orders and building effects now translate from the original disk
  layout to the runtime flags. Older BIQ-backed snapshots recover matching
  masks from the embedded rules.
- Authored BIQ maps use the directional river flags stored on each tile.
  Roads, combat, and freshwater access share these flags. Version 39
  snapshots record which maps use BIQ crossings. Older snapshots restore
  this from the embedded BIQ map.
- Classic Rise of Rome and Quick Start smokes now require rendered unit
  sprites and use isolated settings with the original Civilization III media.
- The economic round resolves current cities by ID. The production chooser
  filters rejected units before ranking, while retaining the per-option RNG
  draw.
- City commerce rounds science and luxury allocations down before sending the
  remainder to taxes. AI city allocation uses the same incremental food
  target and entertainer assignment as reassigning residents from the city screen.
- The Python game and Linux export use the original Civilization III media.
  The startup picker validates the installation. Diplomacy reads the era
  portrait from the original PCX, including when switching contacts or opening
  trade. The unit renderer handles clips with partial facings and shared
  palettes, and can resolve another installation layer of the same unit when
  a scenario INI references missing clips.
- BIQs and original text catalogs detect Western and Cyrillic code pages per
  file. The Evolution installation can use its Cyrillic base rules and
  Civilopedia alongside English campaigns. The `scenarioEncoding` setting
  supplies an explicit code page when needed.
- The Go To shortcut previews a route and confirms it with a left-click.
  Shift-right-clicking an owned city opens its production choices with
  original icons and updates the city label when a choice is made.
- Go To applies each move once and retains unfinished routes when movement
  runs out. Visible steps play the original run animation and any WAV
  assigned to it. Connected railroad steps with passage rights are instant.
- Routine AI moves can animate together while the turn advances. Each unit
  plays its latest step, and combat and player routes retain ordered playback.
- WWII in the Pacific can draw barricades using the original Play the World
  terrain sheet when the higher-priority Conquests sheet lacks that sprite.
- Trade routes are reused until the map, territory, ports, airports,
  naval technology, wars, or blockades change. Each trade query allocates
  resources using the current agreements. Cached routes are rebuilt after a save loads.
- The city screen renders live terrain and the original city yield icons.
  Clicking a tile assigns or releases a worker. Clicking the center
  reallocates citizens while preserving their nationalities. The screen also
  shows original citizen portraits and connected strategic and luxury resources.
- The tile context menu lists owned units and their cargo groups. It provides
  individual activation, bulk fortify and wake, terrain information, foreign
  contacts, and production, hurry, and abandonment actions for owned cities.
- The city screen shows original food and shield icons, granary retention,
  and scrollable improvement and garrison lists.
- The end-turn command recalculates citizen moods and warns before an owned
  city riots. Active disorder persists until the economic round reevaluates
  it, and affected cities play the original Civilization III animation.
  Wealth clears banked shields during the city's production phase.
- Worker orders ask before replacing a competing improvement.
  Railroad and barricade upgrades proceed directly, and an immediately
  completed job stays completed. Workers with an active job offer new jobs
  after the player confirms Stop Work.
- When a worker finishes an installation at the end of the turn, the game
  removes the builder and processes the remaining workers in order.
- Worker orders recognize the Barricades, Clear Jungle, and Clear Pollution BIQ
  variants. Localized records also resolve through their Civilopedia identifiers.
  The unit controls and Science Advisor use the same original worker icons,
  and the map uses the original action clips for recognized orders.
- AI trade offers open an editable deal screen. Declined counteroffers keep
  their terms, and an accepted agreement holds the AI turn until diplomacy closes.
- At war, the deal screen exposes gold and technology terms after a Peace Treaty
  is added for both sides. Removing the treaty clears the draft. Rivals that
  refuse an audience trigger the original Foreign Advisor portrait and notice.
- The Science Advisor prompts at the start of a turn when an owned city can
  research. Disabling ordinary prompts starts available research automatically.
  Free advances still prompt, with a route through the science tree.
- Founding a city opens its city screen with the new city's production and residents.
- Military Advisor alerts show camp rewards, barbarian raids, AI war declarations,
  and civilization defeats using the original portraits and popup art. Alerts
  retain their order and pause turn advancement until acknowledged. Raid and
  defeat details also appear in the turn report.
- Barbarians stay on the tile they actually entered when they change targets
  mid-route, and the step charges movement once. Radar in the same stack can
  wake a fortified barbarian, using the scenario's radar visibility radius.
- Camp-clearing AI skips camps that require declaring war on their occupants.
  Fortification turns human and AI units southeast before the original pose.
- The victory dialog identifies the winner and victory type and offers to
  continue playing or retire to the main menu. F8 opens the Victory Status
  report after elimination and shows the final result, the player's recorded
  score, and comparisons with known rivals. Longer reports scroll.
- Visible combat plays each round with the original unit clips and health bars.
  A casualty stays visible for its death animation. Promotion, defensive
  bombardment, retreat, and artillery impacts use the original animation
  catalog, with WAV effects where the original INI assigns them.
- Fortification and worker assignment play the original INI-configured WAV
  once when the action starts. Playback follows the animation setting and
  the player's sight of other civilizations.
- Manual founding opens the city screen after the settler's original build
  animation. Confirmed disbanding plays the unit's death clip before removal,
  and clearing a camp plays its victory clip before the Military Advisor alert.
- Map selection and Go To use the original cursor art. Go To draws the path
  as a connected line with a turn estimate at the destination and retains
  markers for risky overnight stops at sea. Right-clicking an empty tile opens
  Terrain Info, including after canceling a Go To preview. Left-clicking a
  fortified unit wakes it, and clicking empty ground preserves selection.
- Observer Mode reveals the map, lets the AI run every civilization, and stops
  fast-forward on victory. The observed civilization uses AI difficulty rules.
  In Rise of Rome on Monarch, Rome's Settler costs 27 shields while observing
  and 30 under manual control. Saves reopen under manual control with Rome's
  actual map knowledge.

## Current status

- The Python game remains the reference implementation and has the broadest behavior coverage.
- The generated native engine builds and supports real console gameplay and a substantial native graphical mode.
- Native terrain, cities, units, minimap, unit selection, city management, production choices, and basic advisors are
  usable. The native graphical version is not yet a complete replacement for the Python or original C# game.
- All 775 root-level Python tests passed with the original media available.
  The Rise of Rome graphical checks cover worker replacements, riot warnings,
  city storage, stack commands, multi-turn routing, and save recovery.
  All 21 shipped Conquests campaign and multiplayer BIQs in the Evolution
  installation loaded and decoded the default animations for their starting
  units from the original media.
  Long-term campaign parity remains open.

## Verified bugs and errors

### Legacy Python frontend and the shared Godot project

The missing Python scene dependencies recorded in the December 1 audit were
from the older native launcher. The staged Godot project now starts with one
Rust extension. Its build rejects Python scripts among the shared shell's
resource dependencies. Both current launchers use that shell, and the Python
rules run in a separate process.

The legacy Python frontend remains available for checking feature parity.
Its original scenes still require the py4godot binding.

### Shutdown resource leaks

The Python game now releases scenario UI textures when returning to the main
menu. The Rise of Rome graphical smoke covers this transition. The setup
screens also release their choice templates when leaving the setup scene.
Opening and reopening the advisors, reports, and in-game Preferences in
Rise of Rome no longer leaves scene templates, fonts, or textures at exit.
Closing the Linux game window now runs the same audio cleanup as choosing Exit.
The main-menu smoke opens Load Scenario and closes while the original menu
music is playing. Its verbose shutdown log contains no leaked audio streams or
playback objects.
The advisor smoke reads rendered portraits back through Godot and compares
their pixels with the original PCXs. Its verbose shutdown log contains no
leaked images after moving that readback out of the Python binding.
Godot still reports Python script resources and `ObjectDB` instances at
shutdown. An empty Godot project with the pinned py4godot extension reports
two leaked instances. Adding one Python node and freeing it before exit
raises that to three and leaves the node's script resource in use. Repeated
city screen creation in the native game increases its reported texture leaks.

### Transport visibility tests now read the updated state

The transport test held a previous visibility object after reboarding. The
current visibility record correctly removes `(16, 10)` from active sight and
keeps it in explored terrain. The regression checks both conditions.

### Border expansion now reassigns displaced workers in Rust

The generated engine now stores cleared work assignments and retains the
reallocated city list before computing food. Age of Discovery as Spain on
Monarch previously showed Lisbon growing in eight turns in Rust and seven
in Python. Both modes now use the same seven worked plots and nine stored
food on turn two, and the renderer inputs match.

### Complete gameplay parity is not established

The recorded native and Python campaign runs diverge in production choices and
barbarian composition. A ten-turn Python run of the original Mesoamerica
scenario exercised camp reinforcement, exploration, and combat. Exact campaign
parity with the original C# engine remains open.

In the Age of Discovery check with a worked tile removed, Spain on Monarch had
one gold before advancing to turn 12. The generated engine previously cut
research spending on its local player value while city income still read
the old rates. The cuts now reach the game state before income is recalculated.
Both launchers lowered science from 50% to 40%, reached three gold, and
produced matching map, minimap, city, and HUD inputs through turn 12.
Mesoamerica, Mesopotamia, and Sengoku also matched through turn 12 after
removing a worked tile in each scenario.

## Native graphical-mode limitations

### The graphical interface is a replacement, not a full transpilation of every Python scene

The generated game engine is combined with handwritten native GDScript and Rust host code. Original scene files that
still depend on Python controllers are only partially usable. The current native UI should be evaluated feature by
feature rather than assuming that a visible original background means the whole scene works.

### Map and unit interactions are incomplete

Recent native selection supports tile selection, stack cycling, next/wait/center actions, live unit details, and
right-click movement. Remaining limitations include:

- Only the selected or strongest visible unit is drawn for a stack; there is no full graphical stack roster/menu.
- Repeated clicking cycles units but does not provide multi-selection or group orders.
- The shared interface provides Go To previews, bombardment and rebase targeting,
  and a transport roster with boarding and unloading. Both launchers use the
  shared renderer for visible AI melee, including camera focus and sound.
  The Longbowman and Field Guard fixture checks the final roster after
  playback. AI movement carries forward the resolved game state so casualties
  and raid effects survive the turn boundary.
- Worker orders show legal jobs and turn estimates. Replacement, stop-work,
  founding, and disband confirmations use the current game state.
- The shared Unit Actions menu offers upgrades, pillaging, joining a city,
  and seizing treasure when the scenario rules allow them. Both launchers
  passed the Age of Discovery save and reload check for these orders.
- Both launchers animate worker automation and exploration when started and
  after reloading an order and ending the turn. The automation fixture reached
  tile (56, 52) with the native engine and (53, 53) with Python before starting
  work. Both reached (52, 46) with the scout. With the shared opening camera
  policy, the two resumed scout frames matched pixel for pixel after reloading.
- Both shared launchers support Observer Mode, including AI turns, fast
  forward, full-map inspection, and tile coordinates. The observed turn state
  reopens under manual control with the player's actual map knowledge.
- Some engine commands are available through the console command interface without an equivalent graphical control.
- Routine AI movement plays the last visible step. Continuous playback of
  every movement step and coverage of all scenario-specific combat effects
  still need verification.
- Dragging, minimap navigation, and selection work, but exact isometric hit testing and sprite hit areas can still
  differ from the original in crowded tiles.

### City screen interactions are incomplete

The city screen now includes the worked-tile map, residents, improvements, resources, yields, garrison, current
production, and an upward-opening visual production menu with turn estimates. Current limitations include:

- Click plots to assign or remove workers. Clicking the city center restores
  automatic assignments. The resident controls also offer individual assignments.
- Production is a single current item, not a production queue.
- City abandonment is available with a confirmation that explains garrison
  losses and elimination. City renaming and detailed citizen mood analysis
  remain unavailable in the shared interface.
- The displayed population is the resident count, not Civilization III's demographic population estimate.
- Not all building/resource/era combinations have received visual verification.
- Wealth intentionally has no completion turn estimate and cannot be hurried; this is expected behavior, not a bug.

### Advisor coverage is incomplete

The shared interface uses original assets for the advisor reports, diplomacy,
and trade negotiations. The shared Science Advisor supports the scenario
technology tree, a grid for crowded layouts, era browsing, research queues,
and technology articles from the Civilopedia. Visual parity across custom
scenarios still needs verification. The Domestic Advisor shows the treasury breakdown,
city yields and residents, and lets players adjust spending and select a
government after anarchy.

### Menus, saving, and file selection are limited

Both shared launchers offer named saves, in-game loading, and a file picker
that remembers the last save. The Rust writer stores replay checkpoints.
Checkpoint round-trips are verified for the test campaign; full state
restoration across imported saves and arbitrary BIQ scenarios is unverified.
The shared preferences screen and full legacy main-menu feature set remain
incomplete.

## Rules, saves, and compatibility limits

- Standalone save versions 1–37 have load/advance smoke coverage in the current migration work.
- Pre-25 BIQ saves remain explicitly rejected pending placement and victory-flag migrations.
- Successfully loading and advancing a save once does not prove complete restoration or long-term parity.
- Rust loads saved rule catalogs and restores older authored unit and
  building masks when they match the embedded BIQ records. Historical
  authored saves without embedded scenario records still depend on the
  original BIQ and reconstruct their rules from that file.
- Save decoding is schema-specific. New or unknown fields can be rejected rather than silently preserved.
- Rule records do not imply that their associated gameplay subsystem is implemented or verified.
- Original Civilization III assets are required for the intended appearance. The project does not provide a portable
  redistribution package for those proprietary assets.

## Portability and packaging

The current native setup is tied to a Linux x86-64 Godot extension and local
tool paths. The Python game finds the original asset directory through the
startup picker, `CIV3_HOME`, `C7.ini`, or a standard Linux Steam installation.

Windows, macOS, other architectures, mobile, web, and packaged end-user releases are not verified. There is no
complete asset/settings installer or portable native distribution.

## Performance and test coverage

- Native-versus-Python CPU and memory measurements were limited samples, not comprehensive late-game benchmarks.
- Screenshot checks cover only the displayed scenario and do not validate every era, resource, building, unit, or
  resolution.
- Focused tests and native smoke tests do not replace the complete test suite or long real campaigns.
- Generated Rust emits many warnings. These are mostly non-fatal but can hide more serious regressions.
- Native shutdown leak warnings need separate verification even when no gameplay error is visible.

## Reporting a problem

Record whether the problem occurs in Python, generated native mode, or both. Include the exact UI action or console
command, game/save/scenario version, and a screenshot or log where useful. For production or selection issues, note
the city, current item, selected unit, and whether the first or a later click failed.

Fix native-generation issues in py2rust or shared Python logic rather than hand-editing generated Rust. Small,
predictable Python changes are preferred when they improve both reference and native behavior. Rebuild the actual
Godot shared library before concluding that a native fix works.
