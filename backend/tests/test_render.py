"""Render engine with real ffmpeg on tiny generated media (libx264 unless marked gpu)."""
import json
import subprocess
from pathlib import Path

import pytest

from app import render
from app.media import MediaError, probe
from app.render import Word, escape_filter_path


def _words(seconds: float) -> list[Word]:
    # big chunky words so the yellow highlight covers many pixels
    return [Word(f"WORD{i}", i * 0.5, i * 0.5 + 0.45) for i in range(int(seconds * 2))]


def _frame_rgb(video: Path, t: float, w=540, h=960) -> bytes:
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, check=True)
    return p.stdout


def _yellow_pixels(rgb: bytes) -> int:
    return sum(1 for i in range(0, len(rgb), 3) if rgb[i] > 180 and rgb[i + 1] > 180 and rgb[i + 2] < 90)


def _white_pixels(rgb: bytes) -> int:
    return sum(1 for i in range(0, len(rgb), 3) if min(rgb[i:i + 3]) > 200)


# ---------------------------------------------------------------- path escaping

def test_escape_windows_drive_and_specials():
    s = escape_filter_path(Path(r"D:\clips\work\job_1\clip.ass"))
    assert s == r"D\\:/clips/work/job_1/clip.ass"
    s = escape_filter_path(Path(r"D:\a [b], c; it's\x.ass"))
    assert s == r"D\\:/a \[b\]\, c\; it\\\'s/x.ass"
    assert "\\" + "/" not in s.replace("\\\\:", "")  # no stray backslash path separators


def test_filtergraph_contains_escaped_subtitles_and_layout():
    g = render.build_filtergraph(Path(r"D:\w\c.ass"), None)
    assert r"subtitles=filename=D\\:/w/c.ass" in g
    assert "fontsdir" not in g  # missing dir -> no option
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in g  # foreground fit
    assert "overlay=(W-w)/2:(H-h)/2" in g  # centred
    assert "boxblur" in g


def test_ffmpeg_args_are_a_list_with_faststart_and_aac():
    a = render.ffmpeg_args(Path("in.mp4"), 1.5, 10, Path("c.ass"), Path("o.mp4"), "libx264")
    assert isinstance(a, list) and all(isinstance(x, str) for x in a)
    assert a[a.index("-movflags") + 1] == "+faststart"
    assert a[a.index("-c:a") + 1] == "aac"
    assert a.index("-ss") < a.index("-i")  # input seek


# ---------------------------------------------------------------- real encodes (libx264)

def test_render_x264_vertical_with_audio_and_captions(make_video, tmp_path):
    src = make_video(seconds=4, name="src.mp4")  # 160x90 landscape, black
    out = tmp_path / "out" / "clip.mp4"
    res = render.render_clip(src, _words(4), 0.0, 3.0, out, force_x264=True, fonts_dir=None)
    assert res.encoder == "libx264" and res.fallback_reason is None
    p = probe(out)
    assert (p.width, p.height) == (1080, 1920)
    assert p.has_audio
    assert 2.8 <= p.duration <= 3.3
    assert out.with_suffix(".ass").is_file()
    frame = _frame_rgb(out, 1.2)
    assert _yellow_pixels(frame) > 200, "active word highlight not burned in"
    assert _white_pixels(frame) > 200, "inactive caption words not burned in"


def test_render_offset_clip_shifts_captions(make_video, tmp_path):
    src = make_video(seconds=6, name="src.mp4")
    words = [Word("LATE", 4.0, 5.5)]  # only speech is at 4.0-5.5 in the source
    out = tmp_path / "clip.mp4"
    render.render_clip(src, words, 3.5, 5.5, out, force_x264=True, fonts_dir=None)
    assert _yellow_pixels(_frame_rgb(out, 0.2)) == 0     # clip t=0.2 -> source 3.7: no caption yet
    assert _yellow_pixels(_frame_rgb(out, 1.0)) > 200     # clip t=1.0 -> source 4.5: "LATE" lit
    assert "0:00:00.50" in out.with_suffix(".ass").read_text(encoding="utf-8")


def test_render_into_path_with_spaces_quotes_brackets(make_video, tmp_path):
    """Windows path with drive colon, spaces, ', [ ], comma and ; must survive the subtitles filter."""
    src = make_video(seconds=2, name="src.mp4")
    out = tmp_path / "it's a [weird], dir; ok" / "clip 1.mp4"
    render.render_clip(src, _words(2), 0, 1.5, out, force_x264=True, fonts_dir=None)
    assert _yellow_pixels(_frame_rgb(out, 0.7)) > 200


def test_nvenc_failure_falls_back_to_x264(make_video, tmp_path, monkeypatch):
    monkeypatch.setitem(render.ENCODER_ARGS, "h264_nvenc", ["-c:v", "no_such_encoder_xyz"])
    src = make_video(seconds=2, name="src.mp4")
    res = render.render_clip(src, _words(2), 0, 1.5, tmp_path / "c.mp4", fonts_dir=None)
    assert res.encoder == "libx264"
    assert "h264_nvenc failed" in res.fallback_reason
    assert probe(res.path).height == 1920


def test_both_encoders_failing_raises_and_leaves_no_file(make_video, tmp_path, monkeypatch):
    monkeypatch.setitem(render.ENCODER_ARGS, "h264_nvenc", ["-c:v", "no_such_encoder_xyz"])
    monkeypatch.setitem(render.ENCODER_ARGS, "libx264", ["-c:v", "no_such_encoder_xyz"])
    src = make_video(seconds=2, name="src.mp4")
    with pytest.raises(MediaError, match="Render failed"):
        render.render_clip(src, _words(2), 0, 1.5, tmp_path / "c.mp4", fonts_dir=None)
    assert not (tmp_path / "c.mp4").exists()


def test_progress_reported(make_video, tmp_path):
    src = make_video(seconds=3, name="src.mp4")
    seen = []
    render.render_clip(src, _words(3), 0, 3, tmp_path / "c.mp4", force_x264=True, fonts_dir=None,
                       on_progress=seen.append)
    assert seen and all(0 <= x <= 1 for x in seen) and seen[-1] > 0.8


def test_bad_inputs_rejected(make_video, tmp_path):
    src = make_video(seconds=2, name="src.mp4")
    with pytest.raises(MediaError, match="after its start"):
        render.render_clip(src, [], 2, 1, tmp_path / "c.mp4")
    with pytest.raises(MediaError, match="missing"):
        render.render_clip(tmp_path / "nope.mp4", [], 0, 1, tmp_path / "c.mp4")


# ---------------------------------------------------------------- CLI

def test_cli_renders_job_clip(make_video, db, make_user, tmp_path, capsys):
    from app.jobs import job_dir
    from scripts import render_clip as cli

    src = make_video(seconds=3, name="src.mp4")
    uid = make_user()
    jid = db.execute("INSERT INTO jobs(user_id,mode,kind,status,params) VALUES(?,?,?,?,?)",
                     (uid, "clip", "transcribe", "done", json.dumps({"source_path": str(src)}))).lastrowid
    job_dir(jid).mkdir(parents=True)
    (job_dir(jid) / "transcript.json").write_text(json.dumps({"segments": [{"words": [
        {"w": "हैलो", "start": 0.2, "end": 0.8}, {"w": "दोस्तों", "start": 0.9, "end": 1.6}]}]}), encoding="utf-8")

    assert cli.main(["--job", str(jid), "--force-x264"]) == 0
    out = capsys.readouterr().out
    assert "encoder:  libx264" in out and "1080x1920" in out and "render:" in out
    clip = next((tmp_path / "output" / f"job_{jid}").glob("*.mp4"))
    assert probe(clip).duration == pytest.approx(3, abs=0.3)  # --end defaults to video length when < 60 s


def test_cli_job_without_transcript(db, make_user, capsys):
    from scripts import render_clip as cli

    jid = db.execute("INSERT INTO jobs(user_id,mode,kind) VALUES(?,?,?)", (make_user(), "clip", "transcribe")).lastrowid
    assert cli.main(["--job", str(jid)]) == 2
    assert "no transcript" in capsys.readouterr().err
    assert cli.main(["--job", "9999"]) == 2


# ---------------------------------------------------------------- real NVENC

@pytest.mark.gpu
def test_render_nvenc_real(make_video, tmp_path):
    src = make_video(seconds=3, name="src.mp4")
    res = render.render_clip(src, _words(3), 0, 3, tmp_path / "c.mp4", fonts_dir=None)
    print(f"\nencoder={res.encoder} render={res.seconds}s fallback={res.fallback_reason}")
    assert res.encoder == "h264_nvenc", res.fallback_reason
    assert probe(res.path).height == 1920


def test_bundled_noto_fonts_present_and_passed_to_libass():
    """Captions must use the bundled Noto fonts, not whatever the machine happens to have."""
    names = {p.name for p in render.FONTS_DIR.glob("*.ttf")}
    assert {"NotoSans-Bold.ttf", "NotoSansDevanagari-Bold.ttf"} <= names
    assert not [p for p in render.FONTS_DIR.iterdir() if p.suffix.lower() not in (".ttf", ".otf")], \
        "libass tries to load every file in fontsdir; keep only font files there"
    g = render.build_filtergraph(Path(r"D:\w\c.ass"), render.FONTS_DIR)
    assert ":fontsdir=" + escape_filter_path(render.FONTS_DIR) in g


# ---------------------------------------------------------------- CREATE: render_short

def test_plan_cuts_prefers_line_boundaries():
    assert render.plan_cuts(30, 1, [10, 20]) == [(0.0, 30)]
    pieces = render.plan_cuts(30, 3, [4.0, 9.2, 13.0, 21.1, 26.0])
    assert pieces == [(0.0, 9.2), (9.2, 21.1), (21.1, 30)]  # nearest boundaries to 10 and 20
    no_bounds = render.plan_cuts(30, 3, [])
    assert no_bounds == [(0.0, 10.0), (10.0, 20.0), (20.0, 30)]
    tiny = render.plan_cuts(3, 5, [])
    assert len(tiny) == 5 and tiny[-1][1] == 3 and all(b > a for a, b in tiny)


def _clip(tmp_path, w, h, seconds, name):
    out = tmp_path / name
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={w}x{h}:r=10:d={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def test_render_short_fits_visuals_to_voice(tmp_path):
    land = _clip(tmp_path, 320, 180, 1.0, "land.mp4")    # shorter than its piece -> looped, blur-filled
    port = _clip(tmp_path, 360, 640, 5.0, "port.mp4")    # portrait -> crop-filled
    voice = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=4", str(voice)], check=True)
    visuals = [render.Visual(land, 320, 180), render.Visual(port, 360, 640)]
    res, pieces = render.render_short(visuals, voice, 4.0, _words(4), [1.9], tmp_path / "s.mp4",
                                      force_x264=True, fonts_dir=None)
    assert pieces == [(0.0, 1.9), (1.9, 4.0)]
    info = probe(res.path)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio and abs(info.duration - 4.0) < 0.15
    assert _yellow_pixels(_frame_rgb(res.path, 3.2)) > 200  # captions burned over the second visual


def test_short_filtergraph_crop_vs_blur():
    g = render.short_args([render.Visual(Path("a.mp4"), 1080, 1920), render.Visual(Path("b.mp4"), 1920, 1080)],
                          [(0, 2), (2, 4)], Path("v.wav"), Path(r"D:\x\s.ass"), Path("o.mp4"), "libx264", None)
    graph = g[g.index("-filter_complex") + 1]
    v0, v1 = graph.split(";[1:v]")[0], graph.split(";[1:v]")[1]
    assert "crop=1080:1920" in v0 and "boxblur" not in v0
    assert "boxblur" in v1
    assert "concat=n=2:v=1:a=0" in graph and g[g.index("-map", g.index("[v]") - 2) + 3] == "2:a:0"
    assert g.count("-stream_loop") == 2


def test_render_short_validation(tmp_path):
    with pytest.raises(MediaError, match="at least one visual"):
        render.render_short([], tmp_path / "v.wav", 3, [], [], tmp_path / "o.mp4")
    with pytest.raises(MediaError, match="voice track"):
        render.render_short([render.Visual(tmp_path / "a.mp4", 1, 1)], tmp_path / "v.wav", 3, [], [], tmp_path / "o.mp4")


def test_plan_cuts_never_negative_when_voice_is_shorter_than_min_pieces():
    """Bug: a 3 s voice with 5 visuals produced a piece (4.0, 3) - negative length - because the 1 s
    minimum piece could not fit 5 times. The minimum now shrinks and cuts leave room for later pieces."""
    for dur, n in ((3, 5), (0.8, 3), (4.5, 5)):
        pieces = render.plan_cuts(dur, n, [0.1, 0.2, 2.0])
        assert len(pieces) == n and pieces[0][0] == 0 and pieces[-1][1] == dur
        assert all(b - a > 0 for a, b in pieces), pieces
        assert all(p1[1] == p2[0] for p1, p2 in zip(pieces, pieces[1:]))


# ---------------------------------------------------------------- frame rate (caption sync)

def _src(tmp_path, fps, seconds=3, name=None):
    out = tmp_path / (name or f"src_{fps}fps.mp4")
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s=320x240:r={fps}:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def _fps(path):
    from app.media import probe

    return probe(path).fps


def test_output_fps_rule():
    assert render.output_fps(None) == 30
    assert render.output_fps(1.0) == 30
    assert render.output_fps(23.9) == 30
    assert render.output_fps(23.976) == 30
    assert render.output_fps(24.0) is None and render.output_fps(25.0) is None and render.output_fps(29.97) is None


def test_probe_reads_frame_rate(tmp_path):
    from app.media import _rate

    assert _rate("30000/1001") == pytest.approx(29.97, abs=0.01)
    assert _rate("0/0") is None and _rate(None) is None and _rate("abc") is None
    assert _fps(_src(tmp_path, 25)) == pytest.approx(25)


def test_one_fps_source_still_gets_word_synced_captions(tmp_path):
    """Bug: a WhatsApp voice note converted to a 1 fps black video was rendered at 1 fps, so word-by-word
    captions could only change once a second and lagged behind the voice. Low-fps sources now render at 30."""
    src = _src(tmp_path, 1)
    words = [Word("ALPHA", 0.0, 0.45), Word("BRAVO", 0.5, 0.95), Word("CHARLIE", 1.0, 1.45)]
    res = render.render_clip(src, words, 0, 3, tmp_path / "c.mp4", force_x264=True, fonts_dir=None)
    assert _fps(res.path) == pytest.approx(30)
    a, b = _frame_rgb(res.path, 0.2), _frame_rgb(res.path, 0.7)  # same source frame, different active word
    assert _yellow_pixels(a) > 200 and _yellow_pixels(b) > 200
    assert a != b, "caption did not change between 0.2 s and 0.7 s"


def test_normal_frame_rate_is_kept(tmp_path):
    res = render.render_clip(_src(tmp_path, 25, seconds=2), _words(2), 0, 2, tmp_path / "c.mp4",
                             force_x264=True, fonts_dir=None)
    assert _fps(res.path) == pytest.approx(25)  # no re-timing judder for normal footage


# ---------------------------------------------------------------- framing (fit / left / center / right)

def _two_colour_src(tmp_path, seconds=2):
    """1280x720: left half red, right half blue - so we can see which side a crop kept."""
    out = tmp_path / "halves.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=red:s=640x720:r=25:d={seconds}",
                    "-f", "lavfi", "-i", f"color=c=blue:s=640x720:r=25:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=d={seconds}",
                    "-filter_complex", "[0][1]hstack=2[v]", "-map", "[v]", "-map", "2:a",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)], check=True)
    return out


def _mostly(rgb: bytes) -> str:
    r = sum(rgb[i] for i in range(0, len(rgb), 3))
    b = sum(rgb[i + 2] for i in range(0, len(rgb), 3))
    return "red" if r > 3 * b else "blue" if b > 3 * r else "mixed"


@pytest.mark.parametrize("framing,expected", [("left", "red"), ("right", "blue"), ("center", "mixed")])
def test_crop_framing_keeps_the_chosen_side(tmp_path, framing, expected):
    src = _two_colour_src(tmp_path)
    res = render.render_clip(src, [], 0, 2, tmp_path / f"{framing}.mp4", force_x264=True, fonts_dir=None, framing=framing)
    info = probe(res.path)
    assert (info.width, info.height) == (1080, 1920)
    assert _mostly(_frame_rgb(res.path, 1.0)) == expected


def test_fit_framing_shows_both_sides_with_background(tmp_path):
    res = render.render_clip(_two_colour_src(tmp_path), [], 0, 2, tmp_path / "fit.mp4", force_x264=True, fonts_dir=None)
    assert _mostly(_frame_rgb(res.path, 1.0)) == "mixed"


def test_crop_filtergraph_and_bad_framing(tmp_path):
    g = render.build_filtergraph(Path(r"D:\w\c.ass"), None, None, "right")
    assert "crop=1080:1920:in_w-out_w:(in_h-out_h)/2" in g and "boxblur" not in g
    with pytest.raises(MediaError, match="Unknown framing"):
        render.render_clip(_two_colour_src(tmp_path), [], 0, 1, tmp_path / "x.mp4", framing="diagonal")


def test_rotated_phone_video_reported_as_portrait(tmp_path):
    """Bug: a phone video filmed upright (stored 1920x1080 + a 90 degree rotation flag) was reported as
    landscape, so it was labelled 'Landscape' and treated as wide footage."""
    plain = _src(tmp_path, 25, seconds=1)
    rotated = tmp_path / "rotated.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-display_rotation", "90", "-i", str(plain),
                    "-c", "copy", str(rotated)], check=True)
    assert (probe(plain).width, probe(plain).height) == (320, 240)
    assert (probe(rotated).width, probe(rotated).height) == (240, 320)
