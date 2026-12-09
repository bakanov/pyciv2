"""Stage the Godot shell for the Python merchant campaign."""

import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--renderer', type=Path, default=root / 'build/native')
    parser.add_argument('--output', type=Path, default=root / 'build/merchant-native')
    options = parser.parse_args()
    base = options.renderer.resolve()
    target = options.output.resolve()
    library = Path('native/target/release/libopenciv3_native.so')
    if target.is_relative_to(base):
        parser.error('Choose an output directory outside the base renderer.')
    if not (base / 'project.godot').is_file() or not (base / library).is_file():
        parser.error('Build the renderer with scripts/build-native.py or set OPENCIV3_RENDERER_DIR.')
    if not (target / 'project.godot').is_file():
        target.mkdir(parents=True, exist_ok=True)
        shutil.copytree(base, target, dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns('engine', 'target', '*.rs', '.git'))
    destination = target / library
    origin = (base / library).stat()
    if destination.exists():
        existing = destination.stat()
    else:
        existing = None
    if existing is None or (existing.st_size, existing.st_mtime_ns) != (origin.st_size, origin.st_mtime_ns):
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as scratch:
            binary = Path(scratch) / library.name
            shutil.copy2(base / library, binary)
            binary.replace(destination)
    for name in ('menu_frame.gd', 'harbor_marketplace.gd', 'harbor_order_board.gd', 'harbor_market_art.gd', 'harbor_cargo_symbols.gd', 'harbor_exchange_panel.gd', 'native_interface.gd', 'world_setup.gd',
                 'native_main_menu.gd', 'city_screen.gd', 'native_shell.gd', 'unit_order_panel.gd'):
        shutil.copy2(root / 'C7/native' / name, target / 'native' / name)
    shutil.copytree(root / 'C7/native/merchant_art', target / 'native/merchant_art', dirs_exist_ok=True)
    for source in (root / 'C7/Tests').glob('shared_harbor_*_smoke.gd'):
        tests = target / 'Tests'
        tests.mkdir(exist_ok=True)
        shutil.copy2(source, tests / source.name)

    file = target / 'project.godot'
    project = file.read_text()
    if 'config/custom_user_dir_name=' not in project:
        file.write_text(project.replace('[application]\n', '[application]\n'
                                        'config/use_custom_user_dir=true\n'
                                        'config/custom_user_dir_name="OpenCiv3 Harbor Exchange"\n', 1))


if __name__ == '__main__':
    main()
