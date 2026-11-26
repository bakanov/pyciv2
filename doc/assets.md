# Game assets and local configuration

OpenCiv3 source code and commercial Civilization III content are distributed
separately. Do not commit, upload, or add commercial BIQ, SAV, PCX, FLC, AMB, or
similar game files to this repository. `.gitignore` rejects the common formats.

## Commercial Civilization III media

Keep a legally owned Civilization III Conquests or Complete installation anywhere
outside the checkout. No particular absolute path is required.

Point the game to its top-level installation directory in one of these ways:

1. Set `CIV3_HOME` before launching:

   ```sh
   export CIV3_HOME="/path/to/Civilization III"
   ```

2. Select the directory in **Preferences** in the graphical game.
3. Copy `C7/C7.ini.example` to `C7/C7.ini` and set `civ3InstallDir` under
   `[locations]`. `C7.ini` is local and ignored by Git.

The expected layout includes `Conquests/conquests.biq` and usually `Art`, `Text`,
and `Sounds`. Scenario files are under `Conquests/Scenarios` unless a mod uses a
different layout. The game also checks standard Linux Steam installation paths.

`CIV3_HOME` is used by asset-dependent tests as well. Tests that need media skip
when it is not configured, while the synthetic suite remains self-contained.

## Standalone/open assets

`C7/Assets` is a separate open-assets submodule, not a place for commercial
files. Initialize submodules when cloning:

```sh
git clone --recurse-submodules <repository-url>
cd OpenCiv3
# Or, in an existing checkout:
git submodule update --init --recursive
```

Standalone mode uses packaged/open replacement assets and placeholder graphics.
Enable it in Preferences or set `useStandaloneMode = true` in `C7/C7.ini`. It does
not require a commercial installation, but content coverage differs from classic
media mode.

## Downloaded tooling

Godot, py4godot, virtual environments, exports, and runtime caches are also local
files. Install Godot with `python3 scripts/setup_godot.py` and the binding with
`python3 scripts/setup_py4godot.py`. These directories are ignored and can be
recreated at any time.
