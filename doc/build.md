## Linux x86-64 export

Install the standard Godot 4.7.2 export templates. Run these commands from the
repository root:

```bash
python3 scripts/setup_godot.py
python3 scripts/setup_py4godot.py
scripts/run-godot.sh --headless --import
mkdir -p build/OpenCiv3
scripts/run-godot.sh --headless --export-release "Linux/X11" "$PWD/build/OpenCiv3/OpenCiv3.x86_64"
python3 scripts/stage-python-export.py build/OpenCiv3
```

Set `GODOT_BIN` to the standard Godot executable if it is installed outside
`.tools/godot`. Distribute the entire `build/OpenCiv3` directory. For Civilization
III media, set `CIV3_HOME` to the installation directory or select it when the
game starts. If the Civilization III save directory is read-only, OpenCiv3
stores new games and autosaves in a `Saves` folder beside the writable game
installation or in Godot's per-user data directory. `SaveFolder` in `C7.ini`
selects an explicit location.

A read-only installation can provide `C7.ini` defaults beside the executable.
Media selections and preference changes are saved in Godot's per-user
`C7.ini`. Relative locations are resolved from the file that sets them.
