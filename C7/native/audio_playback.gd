extends AudioStreamPlayer

# Keep Godot's reference-counted audio streams in Godot.
const WAV_LOOP_DISABLED := 1  # ResourceImporterWAV edit/loop_mode value.

var _streams: Dictionary[String, AudioStream] = {}
var _quitting := false


func handle_main_window_close() -> void:
    var tree := get_tree()
    tree.auto_accept_quit = false
    tree.root.close_requested.connect(request_quit)


func cache_stream(path: String) -> bool:
    if _quitting:
        return false
    if _streams.has(path):
        return true
    var audio: AudioStream
    match path.get_extension().to_lower():
        "wav":
            # Civ III WAV effects are triggered by the game or timed by AMB.
            # Many have an empty smpl loop table which Godot otherwise reads as a loop.
            audio = AudioStreamWAV.load_from_file(path, {"edit/loop_mode": WAV_LOOP_DISABLED})
        "mp3":
            var mp3 := AudioStreamMP3.load_from_file(path)
            if mp3 != null and mp3.get_length() > 0.0:
                mp3.loop = true
                audio = mp3
        "ogg", "oga":
            var ogg := AudioStreamOggVorbis.load_from_file(path)
            if ogg != null:
                ogg.loop = true
                audio = ogg
        _:
            push_error("Unsupported audio file: " + path)
    if audio == null:
        return false
    _streams[path] = audio
    return true


func play_cached(path: String, player: AudioStreamPlayer) -> void:
    player.stream = _streams[path]
    player.play()


func stop_stream(player: AudioStreamPlayer) -> void:
    player.stop()
    player.stream = null


func clear_streams() -> void:
    _streams.clear()


func request_quit() -> void:
    if _quitting:
        return
    _quitting = true
    get_parent().call("clear_playback")
    var tree := get_tree()
    # Measure from the stop request so a slow frame can't consume the wait.
    var close_at := Time.get_ticks_msec() + 100
    while Time.get_ticks_msec() < close_at:
        await tree.process_frame
    tree.quit()
