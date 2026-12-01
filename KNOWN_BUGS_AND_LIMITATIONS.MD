# Known bugs and limitations — OpenCiv3

This document covers the current OpenCiv3 Python game and its generated native/Rust version. It distinguishes verified
bugs from incomplete coverage; absence of a feature from this file does not imply that it is implemented or tested.

Compiler-specific limitations are documented in py2rust's `KNOWN_BUGS_AND_LIMITATIONS.MD`. Migration lessons are in
py2rust's `LESSONS_LEARNED.md`.

## Current status

- The Python game remains the reference implementation and has the broadest behavior coverage.
- The generated native engine builds and supports real console gameplay and a substantial native graphical mode.
- Native terrain, cities, units, minimap, unit selection, city management, production choices, and basic advisors are
  usable. The native graphical version is not yet a complete replacement for the Python or original C# game.
- Recent verification used focused tests and native smoke scenarios. It did not prove the entire game, all tests, or
  long-term campaign parity.

## Verified bugs and errors

### Original Python scene scripts are still requested by the native host

Current native startup logs include missing-script/resource errors for original scenes, including:

- `UIElements/MainMenu/MainMenu.py` and `Civ3MenuButton.py`
- `UIElements/Civ3FileDialog.py`
- `UIElements/Preferences.py`
- `UIElements/Civ3TextureRect.py`, `Civ3Checkbox.py`, and `Civ3TextureButton.py`

Some original scenes also attempt to connect signals to methods supplied by those missing scripts. The replacement
native main menu can continue despite these messages, but the affected original scenes are not supported. Native
scenes should remove these dependencies rather than treating the errors as expected behavior.

### Shutdown resource leaks

Godot commonly reports leaked texture RIDs and leaked `ObjectDB` instances when the native game exits. Repeated city
screen creation increases the number of reported texture leaks. Rendering works, but texture caches, scene cleanup,
and ownership of native UI resources need correction.

### Existing transport-visibility test failure

`tests/test_human_units.py::HumanUnitTests::test_unload_from_land_transport_outside_city` currently fails at the
assertion that `(16, 10)` is no longer visible after reboarding a transport.

The failure was reproduced with both the current and original selection implementations, so it is not caused by the
recent unit-selection changes. It remains an open transport/visibility behavior issue and should not be described as
a passing test.

### Complete gameplay parity is not established

The existing migration notes retain an open barbarian ten-turn parity issue. More generally, successful short runs do
not prove exact AI, RNG, combat, diplomacy, visibility, worker, or turn-processing behavior over long campaigns.
Native and Python-reference results still need scenario-based differential testing.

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
- There is no complete go-to route preview, attack confirmation flow, bombard/rebase targeting UI, transport roster
  UI, or animated combat presentation.
- Some engine commands are available through the console command interface without an equivalent graphical control.
- Unit and attack animations are not fully implemented; map unit rendering is primarily static-frame based.
- Dragging, minimap navigation, and selection work, but exact isometric hit testing and sprite hit areas can still
  differ from the original in crowded tiles.

### City screen interactions are incomplete

The city screen now includes the worked-tile map, residents, improvements, resources, yields, garrison, current
production, and an upward-opening visual production menu with turn estimates. Current limitations include:

- The worked-tile map is read-only. Citizen reassignment uses the resident and assignment controls, not direct clicks
  on map tiles.
- Production is a single current item, not a production queue.
- City renaming, abandonment, detailed citizen mood analysis, and some management actions are not exposed in the
  native interface.
- The displayed population is the resident count, not Civilization III's demographic population estimate.
- Not all building/resource/era combinations have received visual verification.
- Wealth intentionally has no completion turn estimate and cannot be hurried; this is expected behavior, not a bug.

### Advisors and diplomacy are simplified

Advisor screens and leader portraits use original assets, but several are report-oriented replacements rather than
full original interfaces. Native diplomacy does not expose the complete negotiation model available in the engine or
Python UI. Advanced trade construction, detailed foreign relationships, and all advisor actions are not verified.

### Menus, saving, and file selection are limited

The native save/load path primarily uses the built-in checkpoint location. A complete native file dialog, preferences
screen, scenario setup flow, and every main-menu action are not implemented. Native checkpoint load/advance coverage
must not be confused with support for every Python save or BIQ scenario.

## Rules, saves, and compatibility limits

- Standalone save versions 1–37 have load/advance smoke coverage in the current migration work.
- Pre-25 BIQ saves remain explicitly rejected pending placement and victory-flag migrations.
- Successfully loading and advancing a save once does not prove complete restoration or long-term parity.
- Save decoding is schema-specific. New or unknown fields can be rejected rather than silently preserved.
- Rule records do not imply that their associated gameplay subsystem is implemented or verified.
- Original Civilization III assets are required for the intended appearance. The project does not provide a portable
  redistribution package for those proprietary assets.

## Portability and packaging

The current native setup is tied to a Linux x86-64 Godot extension and local tool paths. The classic asset resolver
also contains an absolute path to this machine's asset directory. A different checkout location, operating system,
or asset layout requires configuration changes.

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
