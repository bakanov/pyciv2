## Linux x86-64 export

Install the standard Godot 4.7.2 export templates and
[build the shared Rust renderer and generated engine](../README.md#run-the-graphical-game).
From the repository root, export the staged game and launch it.

```bash
python3 scripts/export-native.py build/OpenCiv3
export CIV3_HOME="/path/to/Civilization III"
build/OpenCiv3/OpenCiv3
```

Distribute the whole output directory. The launcher finds the Godot resource
pack, Rust library, and loose game data beside it. The game uses an existing
Civilization III installation. The standard AI mode runs without Python.
The separate `reference` directory supports the opt-in experimental mode,
which needs Python 3.13 or newer. Pass `--debug` to the export script to use
the Godot debug template.

## GitHub Actions

`Export C7 Game` uses the same native build and export scripts. Set the
`PY2RUST_REVISION` repository variable to the full commit SHA of a compatible
revision published in `bakanov/py2rust`. The `py2rust-revision` input can
override it for a manual run. The job installs Python for transpilation,
checks the exported resource pack, and plays two turns in the packaged game
with an empty executable search path before uploading the complete Linux bundle.
The staged project and the resource pack are checked for Python scripts and
bundled runtimes. Their Godot extension is the shared OpenCiv3 Rust library.

## Run the Python engine locally

Run `scripts/run-reference.sh` after building the shared frontend. Godot loads
the Rust extension, which starts the Python rules engine as a separate process.
Both launchers use standard Godot and the same staged scenes.

See [save and media configuration](assets.md) for `CIV3_HOME` and `C7.ini`.
