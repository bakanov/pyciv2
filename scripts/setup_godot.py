"""Install the pinned standard Godot release for Linux x86-64."""
import hashlib
import platform
import shutil
import sys
import urllib.request
from pathlib import Path
from zipfile import ZipFile

VERSION = "4.7.2"
ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_NAME = f"Godot_v{VERSION}-stable_linux.x86_64.zip"
BINARY_NAME = ARCHIVE_NAME.removesuffix(".zip")
URL = f"https://github.com/godotengine/godot/releases/download/{VERSION}-stable/{ARCHIVE_NAME}"
SHA256 = "cadd3204e728a35d3f13adb7fd0d7902636b79f6b95c40c265eb73b6c35329e4"


def main() -> None:
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("Godot setup requires Linux x86-64")
    cache = ROOT / ".tools"
    archive = cache / f"godot-{VERSION}-standard.zip"
    cache.mkdir(exist_ok=True)
    if not archive.exists():
        temporary = archive.with_suffix(".zip.part")
        print(f"Downloading {URL}", flush=True)
        urllib.request.urlretrieve(URL, temporary)
        temporary.replace(archive)
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA256:
            raise ValueError(f"Checksum mismatch: {archive}")
    destination = cache / "godot"
    destination.mkdir(exist_ok=True)
    with ZipFile(archive) as package:
        with package.open(BINARY_NAME) as source, (destination / BINARY_NAME).open("wb") as output:
            shutil.copyfileobj(source, output)
    executable = destination / BINARY_NAME
    executable.chmod(0o755)
    print(f"Installed standard Godot {VERSION} at {executable}")


if __name__ == "__main__":
    main()
