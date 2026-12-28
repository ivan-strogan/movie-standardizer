from pathlib import Path

import pytest

from movie_standardizer.media import framerate
from movie_standardizer.media.encoder import _build_command
from movie_standardizer.media.streams import ProbeResult, VideoStream

FILM = "24000/1001"
NTSC = "30000/1001"


@pytest.mark.parametrize("fps", [23.976, 23.975, 23.97, 24000 / 1001, 29.97, 30000 / 1001])
def test_standard_rates_left_alone(fps):
    assert framerate.target_rate(fps) is None


@pytest.mark.parametrize("fps,want", [
    (23.077, FILM), (24.0, FILM), (25.0, FILM), (26.9, FILM),
    (27.0, NTSC), (30.0, NTSC), (50.0, NTSC), (59.94, NTSC), (60.0, NTSC),
])
def test_nearest_of_the_two(fps, want):
    assert framerate.target_rate(fps) == want


def test_unknown_rate_left_alone():
    assert framerate.target_rate(0) is None
    assert framerate.target_rate(-1) is None


def test_parse_rate():
    assert framerate.parse_rate("24000/1001") == pytest.approx(23.976, abs=1e-3)
    assert framerate.parse_rate("25") == 25.0
    for bad in ("", "0/0", "abc", None):
        assert framerate.parse_rate(bad) == 0.0


def _cmd(fps_target):
    video = VideoStream(0, "h264", 1920, 1080, "25", 8, True)
    result = ProbeResult(Path("/in.mkv"), video, [], [], 100.0, 1)
    return _build_command(Path("/in.mkv"), Path("/out.mkv"), [], result, 30, None, None, fps_target)


def test_filter_added_for_odd_rate():
    cmd = _cmd(FILM)
    assert cmd[cmd.index("-vf") + 1] == "fps=24000/1001"


def test_no_filter_when_already_standard():
    assert "-vf" not in _cmd(None)


def test_describe():
    assert framerate.describe(25.0, FILM) == "25.000 -> 23.976 fps"
    assert framerate.describe(23.976, None) == "23.976 fps (unchanged)"
