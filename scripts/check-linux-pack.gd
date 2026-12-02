extends SceneTree

const UNSUPPORTED_EXTENSIONS := ["cs", "csproj", "sln", "lua", "luac", "dll", "exe", "dylib", "pyd", "ico", "icns", "bat", "cmd", "ps1"]
const UNUSED_BINDING_FILES := ["dependencies.txt", "get_pip.py", "install_dependencies.py"]

func unsupported_entry(name: String) -> bool:
    name = name.to_lower().trim_suffix(".remap")
    if name in [".mono", "mono", "pocketpy", "godot-pocketpy"] or name.get_extension() in UNSUPPORTED_EXTENSIONS:
        return true
    if name.ends_with(".runtimeconfig.json") or name.ends_with(".deps.json"):
        return true
    if name.begins_with("cpython-") and not name.ends_with("-linux64"):
        return true
    for prefix in ["libmono", "libpocketpy", "libcoreclr", "libhostfxr", "libhostpolicy"]:
        if name.begins_with(prefix):
            return true
    return false

func _initialize() -> void:
    var arguments := OS.get_cmdline_user_args()
    if arguments.size() != 1 or not ProjectSettings.load_resource_pack(arguments[0]):
        printerr("Could not mount the Linux export resource pack")
        quit(1)
        return
    if not FileAccess.file_exists("res://project.binary") or not FileAccess.file_exists("res://PythonGame.py"):
        printerr("The resource pack is missing the Godot project or Python gameplay entry point")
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
            var original := name.to_lower().trim_suffix(".remap")
            if folder == "res://addons/py4godot" and original in UNUSED_BINDING_FILES:
                printerr("Unused dependency installer in the Linux resource pack: ", folder.path_join(name))
                quit(1)
                return
            if unsupported_entry(name):
                printerr("Unsupported file in the Linux resource pack: ", folder.path_join(name))
                quit(1)
                return
    print("Linux resource pack contains the Python game and passed the unsupported file check")
    quit(0)
