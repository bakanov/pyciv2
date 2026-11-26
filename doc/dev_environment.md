# Development environment

OpenCiv3 development targets Linux x86-64. Use standard Godot 4.7.2 and
the pinned py4godot runtime. The setup and launch commands are in the
[repository README](../README.md#run-the-graphical-game).

Open `C7/project.godot` in the standard Godot editor to work on scenes.
Python gameplay modules live in `C7/openciv3`. Godot-facing scripts live
alongside their scenes under `C7`.

Run the Python tests from the repository root with Python 3.14.

```bash
PYTHONPATH=C7 python3.14 -m unittest discover -s tests
```

Set `CIV3_HOME` to a Civilization III installation for asset-dependent
checks. The [build instructions](build.md) cover the Linux export. No .NET SDK
or C# tooling is required.
