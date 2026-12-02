extends SceneTree

func _initialize() -> void:
    call_deferred("run_test")

func run_test() -> void:
    var probe := Node.new()
    probe.set_script(load("res://Tests/UnitMediaSmoke.py"))
    root.add_child(probe)
    if not probe.call("run"):
        push_error("UNIT_MEDIA_SMOKE: failed")
        quit(1)
        return
    var audio := root.get_node("GlobalAudioManager")
    audio.call("play_path", "Sfx", "Art/Units/Legionary/LegionaryRunFoot1.wav")
    var footstep: AudioStreamWAV
    for child in audio.get_children():
        if child is AudioStreamPlayer and child.bus == "Sfx":
            footstep = child.stream as AudioStreamWAV
            break
    if footstep == null or footstep.get_length() <= 0.0 or footstep.loop_mode != AudioStreamWAV.LOOP_DISABLED:
        push_error("UNIT_MEDIA_SMOKE: original Legionary footstep did not load as a one-shot WAV")
        quit(1)
        return
    audio.call("clear_playback")
    print("UNIT_MEDIA_SMOKE: PASS — Python unit textures, cache invalidation, and original one-shot Legionary audio")
    probe.queue_free()
    await process_frame
    quit(0)
