## Linux x86-64 export

Install the standard Godot 4.7.2 export templates and initialize the Assets
submodule. Run these commands from the repository root:

```bash
git submodule update --init --recursive
python3 scripts/setup_godot.py
python3 scripts/setup_py4godot.py
python3 .github/scripts/generate_asset_credits.py C7
scripts/run-godot.sh --headless --import
mkdir -p build/OpenCiv3
scripts/run-godot.sh --headless --export-release "Linux/X11" "$PWD/build/OpenCiv3/OpenCiv3.x86_64"
python3 scripts/stage-python-export.py build/OpenCiv3
```

Set `GODOT_BIN` to the standard Godot executable if it is installed outside
`.tools/godot`. Distribute the entire `build/OpenCiv3` directory. For Civilization
III media, set `CIV3_HOME` to the installation directory or select it in Preferences.
