extends SceneTree

const RUST_EXTENSION := "res://native/openciv3.gdextension"
const UNSUPPORTED_EXTENSIONS := [
    "cs", "csproj", "sln", "lua", "luac", "dll", "exe", "dylib", "pyd", "ico", "icns",
    "bat", "cmd", "ps1", "py", "pyc", "pyo", "pyw",
]

func unsupported_entry(name: String) -> bool:
    name = name.to_lower().trim_suffix(".remap")
    if name in [".mono", "mono", "pocketpy", "godot-pocketpy", "py4godot", "__pycache__"] \
            or name.get_extension() in UNSUPPORTED_EXTENSIONS:
        return true
    if name.ends_with(".runtimeconfig.json") or name.ends_with(".deps.json"):
        return true
    if name.begins_with("cpython-"):
        return true
    for prefix in ["libmono", "libpocketpy", "libcoreclr", "libhostfxr", "libhostpolicy", "libpython"]:
        if name.begins_with(prefix):
            return true
    return false

func _initialize() -> void:
    var arguments := OS.get_cmdline_user_args()
    if arguments.size() != 1 or not ProjectSettings.load_resource_pack(arguments[0]):
        printerr("Could not mount the Linux export resource pack")
        quit(1)
        return
    var entry_point := "res://native/native_shell.tscn.remap"
    if not FileAccess.file_exists("res://project.binary") or not FileAccess.file_exists(entry_point):
        printerr("The resource pack is missing the Godot project or gameplay entry point: ", entry_point)
        quit(1)
        return
    var extensions := FileAccess.get_file_as_string("res://.godot/extension_list.cfg").strip_edges()
    if extensions != RUST_EXTENSION or not FileAccess.file_exists(RUST_EXTENSION):
        printerr("The Linux resource pack must load the shared Rust extension")
        quit(1)
        return
    for path in ["res://Text/credits.txt", "res://Text/NOTICE.md"]:
        if FileAccess.get_file_as_string(path).strip_edges().is_empty():
            printerr("The Linux resource pack is missing credits text: ", path)
            quit(1)
            return
    var paving_atlas := "res://native/merchant_art/cobblestone.pcx"
    if FileAccess.get_file_as_bytes(paving_atlas).is_empty():
        printerr("The Linux resource pack is missing the Cobblestone Road atlas: ", paving_atlas)
        quit(1)
        return
    if DirAccess.dir_exists_absolute("res://Assets") or DirAccess.dir_exists_absolute("res://GameModes/standalone"):
        printerr("The Linux resource pack includes substitute game media")
        quit(1)
        return
    var directories := ["res://"]
    while not directories.is_empty():
        var folder: String = directories.pop_back()
        for name in DirAccess.get_directories_at(folder):
            if unsupported_entry(name):
                printerr("Unsupported directory in the Linux resource pack: ", folder.path_join(name))
                quit(1)
                return
            directories.append(folder.path_join(name))
        for name in DirAccess.get_files_at(folder):
            var resource := folder.path_join(name)
            var extension := name.to_lower().trim_suffix(".remap").get_extension()
            if unsupported_entry(name) or (extension == "gdextension" and resource != RUST_EXTENSION):
                printerr("Unsupported file in the Linux resource pack: ", resource)
                quit(1)
                return
    print("Linux resource pack passed the native game file check")
    quit(0)
