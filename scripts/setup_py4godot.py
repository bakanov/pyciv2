"""Install the pinned py4godot binding for Linux x86-64."""
import argparse
import hashlib
import platform
import shutil
import sys
import urllib.request
from pathlib import Path
from zipfile import ZipFile

VERSION = "4.7-alpha21"
ROOT = Path(__file__).resolve().parents[1]
URL = f"https://github.com/niklas2902/py4godot/releases/download/{VERSION}/py4godot.zip"
# The game uses the bundled interpreter and requires no pip bootstrap.
BOOTSTRAP_FILES = frozenset({"dependencies.txt", "get_pip.py", "install_dependencies.py"})
UNSUPPORTED_SUFFIXES = {
    ".cs", ".csproj", ".sln", ".lua", ".luac",
    ".dll", ".exe", ".dylib", ".pyd", ".ico", ".icns", ".bat", ".cmd", ".ps1",
}


def unsupported_entry(name: str) -> bool:
    name = name.casefold()
    return (Path(name).suffix in UNSUPPORTED_SUFFIXES
            or name in {".mono", "mono", "pocketpy", "godot-pocketpy"}
            or name.endswith((".runtimeconfig.json", ".deps.json"))
            or name.startswith(("libmono", "libpocketpy", "libcoreclr", "libhostfxr", "libhostpolicy"))
            or (name.startswith("cpython-") and not name.endswith("-linux64")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64":
        parser.error("py4godot setup requires Linux x86-64")
    cache = ROOT / ".tools"
    cache.mkdir(exist_ok=True)
    archive = cache / f"py4godot-{VERSION}.zip"
    if not archive.exists():
        temporary = archive.with_suffix(".zip.part")
        print(f"Downloading {URL}", flush=True)
        urllib.request.urlretrieve(URL, temporary)
        temporary.replace(archive)
    expected = "7fa28db6e5614523a4a9e092ca2e75fb76dfa1f4c385aaf6dd624eb33bf3eb4c"
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch: {archive}")
    destination = ROOT / "C7/addons/py4godot"
    with ZipFile(archive) as package:
        descriptor = next(n for n in package.namelist() if n.endswith("/py4godot/python.gdextension"))
        prefix = descriptor.removesuffix("python.gdextension")
        for entry in package.infolist():
            if not entry.filename.startswith(prefix):
                continue
            relative = Path(entry.filename.removeprefix(prefix))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"Unsafe archive path: {entry.filename}")
            target = destination / relative
            if ((len(relative.parts) == 1 and relative.name in BOOTSTRAP_FILES)
                    or any(unsupported_entry(part) for part in relative.parts)):
                if not entry.is_dir():
                    target.unlink(missing_ok=True)
                continue
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.open(entry) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
                target.chmod((entry.external_attr >> 16) & 0o777 or 0o644)
    extension = destination / "python.gdextension"
    configuration, section, libraries = extension.read_text().partition("[libraries]")
    linux_targets = {"linux.debug.x86_64", "linux.release.x86_64"}
    linux_libraries = {
        key.strip(): value.strip()
        for line in libraries.splitlines()
        for key, _, value in [line.partition("=")]
        if key.strip() in linux_targets
    }
    if linux_libraries.keys() != linux_targets:
        raise ValueError("Binding descriptor is missing a Linux x86-64 library")
    entries = "\n".join(f"{key} = {value}" for key, value in linux_libraries.items())
    extension.write_text(f"{configuration}{section}\n{entries}\n")
    registration = ROOT / "C7/.godot/extension_list.cfg"
    registration.parent.mkdir(exist_ok=True)
    lines = registration.read_text().splitlines() if registration.exists() else []
    lines = [line for line in lines if not any(unsupported_entry(part) for part in Path(line).parts)]
    binding = "res://addons/py4godot/python.gdextension"
    if binding not in lines:
        lines.append(binding)
    registration.write_text("\n".join(lines) + "\n")
    print(f"Installed py4godot {VERSION} in {destination}")


if __name__ == "__main__":
    main()
