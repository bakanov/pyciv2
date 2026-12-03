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

2. Select **Locate Civilization III Files** on the startup screen. Both
   gameplay modes use your saved selection. The picker validates the rules,
   terrain sheets, and other files needed to display the game.
3. Copy `C7/C7.ini.example` to `C7/C7.ini` and set `civ3InstallDir` under
   `[locations]`. `C7.ini` is local and ignored by Git.

The expected layout includes `Conquests/conquests.biq` and usually `Art`, `Text`,
and `Sounds`. Scenario files are under `Conquests/Scenarios` unless a mod uses a
different layout. The game also checks standard Linux Steam installation paths.

`CIV3_HOME` is used by asset-dependent tests as well. Tests that need media skip
when it is not configured, while the synthetic suite remains self-contained.

The shared Rust renderer reads the original media from this installation,
including scenario search paths. The selected location is saved in Godot's
per-user data directory.

## Save location

To set the starting folder for Save Game and Load Game, add `SaveFolder` to
the `[locations]` section of `C7/C7.ini`. For an exported Linux game, put
`C7.ini` next to the executable. Paths are relative to the INI file that sets
them. Spaces are supported without quotes.

```ini
[locations]
SaveFolder = ../Saved Games
```

Both gameplay modes use the setting and write autosaves in their own
subdirectories under `autosaves`. A recent save you opened or wrote can still
determine where the picker opens. With no setting, the shared game uses Godot's
per-user data directory.

## Downloaded tooling

Godot, virtual environments, exports, and runtime caches are local files.
Install the Godot editor with `python3 scripts/setup_godot.py`.
