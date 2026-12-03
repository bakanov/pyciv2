# Development environment

OpenCiv3 development targets Linux x86-64. The
[repository README](../README.md#run-the-graphical-game) shows how to build
the shared project and start either gameplay engine with standard Godot 4.7.2.

The shared graphical project starts from `C7/native/native_shell.tscn`.
Edit its source scenes and scripts under `C7`, then rerun the build to stage
the changes. Open `build/native/project.godot` in the editor to inspect
the staged project. The Python gameplay modules live in `C7/openciv3` and
the reference subprocess entry point is `C7/civ3_console/reference_host.py`.
The historical Python frontend's texture adapter lives in `C7/Textures`.
Its launch and export settings are archived as text in `C7/legacy-config`.
Use the staged project when running or editing the game.

Run the Python tests from the repository root with the reference environment.

```bash
PYTHONPATH=C7 .venv/bin/python -m unittest discover -s tests
```

Set `CIV3_HOME` to a Civilization III installation for asset-dependent
checks. The [build instructions](build.md) cover the Linux export. No .NET SDK
or C# tooling is required.
