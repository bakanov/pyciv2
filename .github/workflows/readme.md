# GitHub Actions

`test-action.yml` runs the Python unit tests.

`export-c7.yml` transpiles the game with the pinned `PY2RUST_REVISION`,
builds the shared Rust GDExtension, and packages it with standard Godot
for Linux x86-64. The uploaded `.tgz` runs without Python.
See the [build instructions](../../doc/build.md#github-actions).
