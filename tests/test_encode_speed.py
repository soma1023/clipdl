"""書き出しの速さ（速い = NVENC p4 / 高画質 = p5 の 2 段階）。"""
import os

import pytest

from clipdl.core import ffmpeg as ff
from clipdl.core.ffmpeg import DEFAULT_ENCODE_SPEED, ENCODE_SPEEDS, encoder_args, video_encode_args

ENC = {e.name: e for e in ff.ENCODER_CANDIDATES}


def _value(args, flag):
    return args[list(args).index(flag) + 1]


def test_default_is_fast():
    from clipdl.core.downloader import DownloadOptions
    from clipdl.core.settings import Settings
    assert DEFAULT_ENCODE_SPEED == "fast"
    assert Settings().encode_speed == "fast"
    assert DownloadOptions(output_dir=".").encode_speed == "fast"


@pytest.mark.parametrize("speed, preset", [("fast", "p4"), ("quality", "p5")])
def test_nvenc_preset_per_speed_keeps_quality_target(speed, preset):
    args = encoder_args(ENC["h264_nvenc"], speed)
    assert _value(args, "-preset") == preset
    # 画質の目標値などはそのまま
    assert _value(args, "-tune") == "hq" and _value(args, "-rc") == "vbr" and _value(args, "-cq") == "19"
    assert _value(args, "-b:v") == "0"


def test_only_two_levels():
    assert ENCODE_SPEEDS == ("fast", "quality")


@pytest.mark.parametrize("name, flag, fast, keep", [
    ("h264_qsv", "-preset", "fast", ("-global_quality", "20")),
    ("h264_amf", "-quality", "balanced", ("-qp_i", "19")),
    ("libx264", "-preset", "fast", ("-crf", "18")),
])
def test_other_encoders_change_only_speed_value(name, flag, fast, keep):
    assert _value(encoder_args(ENC[name], "fast"), flag) == fast
    for s in ENCODE_SPEEDS:
        assert _value(encoder_args(ENC[name], s), keep[0]) == keep[1]


def test_quality_matches_previous_settings():
    # 「高画質」はこの機能の前と同じ設定
    for e in ff.ENCODER_CANDIDATES:
        assert encoder_args(e, "quality") == e.args


@pytest.mark.parametrize("name", ["h264_mf", "libopenh264"])
def test_encoders_without_speed_option_are_unchanged(name):
    for s in ENCODE_SPEEDS:
        assert encoder_args(ENC[name], s) == ENC[name].args


def test_unknown_speed_falls_back_to_default():
    assert encoder_args(ENC["h264_nvenc"], "smallest") == encoder_args(ENC["h264_nvenc"], DEFAULT_ENCODE_SPEED)
    assert encoder_args(ENC["h264_nvenc"], None) == encoder_args(ENC["h264_nvenc"], "fast")


def test_video_encode_args_uses_speed():
    a = video_encode_args("60", encoder=ENC["h264_nvenc"], speed="quality")
    assert _value(a, "-c:v") == "h264_nvenc" and _value(a, "-preset") == "p5"
    assert _value(video_encode_args(None, encoder=ENC["h264_nvenc"]), "-preset") == "p4"


def test_cfr_conversion_passes_speed(monkeypatch, tmp_path):
    from clipdl.core import cfr
    seen = {}
    monkeypatch.setattr(cfr, "run_with_progress", lambda args, *a, **k: seen.setdefault("args", args))
    cfr.convert_to_cfr(tmp_path / "a.mp4", tmp_path / "b.mp4", "60", 10, encoder=ENC["h264_nvenc"],
                       speed="quality")
    assert _value(seen["args"], "-preset") == "p5"


def test_cli_option(monkeypatch, tmp_path):
    for k in ("CLIPDL_CONFIG_DIR", "CLIPDL_CACHE_DIR", "CLIPDL_DATA_DIR", "CLIPDL_LOG_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k))
    from clipdl.cli import main as cli
    from clipdl.core.settings import Settings
    p = cli.build_parser()          # 指定しないときは保存している設定（初期値は速い）
    assert p.parse_args(["x"]).encode_speed == "fast"
    s = Settings()
    s.encode_speed = "quality"
    s.save()
    assert cli.build_parser().parse_args(["x"]).encode_speed == "quality"
    assert p.parse_args(["--encode-speed", "quality", "x"]).encode_speed == "quality"


# --- 画面（簡単な 2 択と詳細設定の 5 段階が連動する） ---

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def window(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for k in ("CLIPDL_CONFIG_DIR", "CLIPDL_CACHE_DIR", "CLIPDL_DATA_DIR", "CLIPDL_LOG_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k))
    from clipdl.core.settings import Settings
    from clipdl.gui.main_window import MainWindow
    w = MainWindow(Settings())
    w._fetch_timer.timeout.disconnect()
    yield w
    w.bridge.shutdown()
    w.deleteLater()
    app.processEvents()


def _saved():
    from clipdl.core.settings import Settings
    return Settings.load().encode_speed


def _items(c):
    return [c.itemData(i) for i in range(c.count())]


def test_both_selectors_start_at_fast(window):
    w = window
    assert w.speed_simple.currentData() == "fast" and w.speed_adv.currentData() == "fast"
    assert _items(w.speed_simple) == ["fast", "quality"] == _items(w.speed_adv)
    assert w.speed_simple.currentText() == "速い"


def test_download_screen_choice_updates_advanced_and_saves(window):
    w = window
    w.speed_simple.setCurrentIndex(w.speed_simple.findData("quality"))
    assert w.speed_adv.currentData() == "quality"
    assert _saved() == "quality"
    assert w._make_spec("https://a/b", [], None).download.encode_speed == "quality"


def test_advanced_choice_updates_download_screen_and_saves(window):
    w = window
    w.speed_adv.setCurrentIndex(w.speed_adv.findData("quality"))
    assert w.speed_simple.currentData() == "quality" and _saved() == "quality"
    w.speed_adv.setCurrentIndex(w.speed_adv.findData("fast"))
    assert w.speed_simple.currentData() == "fast" and _saved() == "fast"


def test_saved_choice_is_restored_on_start(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for k in ("CLIPDL_CONFIG_DIR", "CLIPDL_CACHE_DIR", "CLIPDL_DATA_DIR", "CLIPDL_LOG_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k))
    from clipdl.core.settings import Settings
    from clipdl.gui.main_window import MainWindow
    s = Settings()
    s.encode_speed = "quality"
    s.save()
    w = MainWindow(Settings.load())
    try:
        assert w.speed_adv.currentData() == "quality"
        assert w.speed_simple.currentData() == "quality"
    finally:
        w.bridge.shutdown()
        w.deleteLater()
        app.processEvents()
