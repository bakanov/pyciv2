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
- Git with submodule support
- Optional: a legally owned Civilization III Conquests or Complete installation

Commercial Civilization III files are **not included** and must stay outside the
repository. See [asset configuration](doc/assets.md).

## Clone

```bash
git clone --recurse-submodules <repository-url> OpenCiv3
cd OpenCiv3
```

If the repository is already cloned, initialize its open-assets and UI
submodules with:

```bash
git submodule update --init --recursive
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

Install the pinned standard Godot release and Python binding. Both installers
verify release checksums and download only Linux x86-64 binaries:

```bash
python3 scripts/setup_godot.py
python3 scripts/setup_py4godot.py
```

Set classic media or configure standalone/open assets as described in
[asset configuration](doc/assets.md), then launch:

```bash
scripts/run-godot.sh --rendering-method gl_compatibility
```

The launcher uses `.tools/godot/Godot_v4.7.2-stable_linux.x86_64`. To use another
standard Godot 4.7.2 executable:

```bash
GODOT_BIN=/path/to/godot scripts/run-godot.sh
```

No C# or .NET build is required. Godot uses its bundled Python runtime; `.venv`
is only for development and console use.

### Saves and media

**Load Game** accepts native `.c7py` saves, legacy OpenCiv3 `.json`/`.zip` saves,
and Conquests `.sav` files when classic media is configured. A legacy ZIP must
contain one JSON save.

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

Run frontend smoke tests:

```bash
scripts/run-godot.sh --headless --script res://Tests/main_menu_smoke.gd
scripts/run-godot.sh --rendering-method gl_compatibility \
  --script res://Tests/scenario_gameplay_smoke.gd
```

Asset-dependent Python tests use `CIV3_HOME` or `OPENCIV3_TEST_MEDIA` and skip
when media is unavailable. Godot smoke tests use `CIV3_HOME` or the settings in
`C7/C7.ini`. Godot currently reports texture and resource leaks during shutdown.

## Project layout

- `C7/strategy` — reusable game-independent algorithms and contracts
- `C7/civ` — reusable civilization-family interfaces and values
- `C7/openciv3` — Civ3 rules, game logic, models, importers, and persistence
- `C7/civ3_ai` — documented, replaceable nonhuman decision engine
- `C7/civ3_console` — Godot-free text frontend
- `C7/Assets` — separate open-assets submodule, not commercial media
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
