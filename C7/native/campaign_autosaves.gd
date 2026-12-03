extends RefCounted

var folder: String
var extension: String
var latest := ""


func _init(save_directory: String, mode: String, save_extension: String) -> void:
    var session := "%d-%d-%d" % [int(Time.get_unix_time_from_system()), OS.get_process_id(), Time.get_ticks_msec()]
    var root := ProjectSettings.globalize_path(save_directory).path_join("autosaves")
    folder = root.path_join(mode).path_join(session)
    extension = save_extension


func write(game: Node, turn: int, keep: int) -> String:
    var path := ""
    if turn == 0 or keep > 0:
        var result := DirAccess.make_dir_recursive_absolute(folder)
        if result != OK:
            return error_string(result)
        path = folder.path_join("Auto-Turn-%03d.%s" % [turn, extension])
        var saved: String = game.save_game(path)
        if not saved.begins_with("Saved "):
            return saved
        latest = path
    elif not DirAccess.dir_exists_absolute(folder):
        return ""
    var directory := DirAccess.open(folder)
    if directory == null:
        return "Could not reopen the autosave directory"
    var old := []
    for name in directory.get_files():
        var base := name.get_basename().trim_prefix("Auto-Turn-")
        if name.get_extension() == extension and name.begins_with("Auto-Turn-") \
                and base.is_valid_int() and base.to_int() > 0 and not directory.is_link(name):
            old.append([base.to_int(), name])
    old.sort_custom(func(a: Array, b: Array): return a[0] > b[0])
    var remaining := keep - int(turn > 0 and not path.is_empty())
    for entry: Array in old:
        if folder.path_join(entry[1]) == path:
            continue
        if remaining > 0:
            remaining -= 1
        else:
            var result := directory.remove(entry[1])
            if result != OK:
                return "Could not remove an expired autosave: " + error_string(result)
    if not FileAccess.file_exists(latest):
        latest = folder.path_join("Auto-Turn-000." + extension)
    return ""
