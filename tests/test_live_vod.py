"""配信中の Twitch アーカイブを読み込んだときの扱い（画面・注意・チャットの取り方）。"""
import os
from pathlib import Path

import pytest

from clipdl.core import pipeline
from clipdl.core.chat.base import ChatUnavailable
from clipdl.core.downloader import ClipOutput, DownloadOptions
from clipdl.core.models import ClipRange, CutMode, VideoInfo


def _info(in_progress=True, duration=3 * 3600 + 12 * 60 + 5):
    return VideoInfo(url="https://www.twitch.tv/videos/1", id="1", extractor="twitchvod", title="t",
                     channel="c", duration=duration, thumbnail=None, upload_date="20261213",
                     live_status="is_live" if in_progress else "was_live", has_live_chat=False,
                     fps=60, width=1920, height=1080, raw={}, in_progress=in_progress)


# --- 動画情報 ---

def test_extract_info_marks_inprogress_vod(monkeypatch):
    from clipdl.core import ytdl
    raw = {"id": "1", "extractor_key": "TwitchVod", "is_live": True, "live_status": "is_live",
           "title": "t", "duration": 100, "formats": []}

    class FakeYDL:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, *a, **k): return dict(raw)
        def sanitize_info(self, info): return info

    monkeypatch.setattr(ytdl.yt_dlp, "YoutubeDL", FakeYDL)
    info = ytdl.extract_info("https://www.twitch.tv/videos/1")
    assert info.in_progress is True and info.duration == 100


# --- パイプライン（コマンド版でも出る注意・チャットの区間） ---

def _run(tmp_path, monkeypatch, info, cut_mode, ranges, save_chat=False):
    def fake_download(info, opts, clip, on_progress, cancel):
        p = tmp_path / f"clip{clip.index if clip else 0}.mp4"
        p.write_bytes(b"")
        return ClipOutput(p, clip)

    monkeypatch.setattr(pipeline, "download_clip", fake_download)
    spec = pipeline.JobSpec(url=info.url, ranges=ranges, save_chat=save_chat, info=info,
                            download=DownloadOptions(output_dir=tmp_path, cut_mode=cut_mode))
    return pipeline.run_job(spec)


def test_fast_cut_of_live_vod_warns(tmp_path, monkeypatch):
    r = _run(tmp_path, monkeypatch, _info(), CutMode.FAST, [ClipRange(60, 75, 1)])
    assert pipeline.LIVE_FAST_WARNING in r.warnings


@pytest.mark.parametrize("info, mode, ranges", [
    (_info(), CutMode.PRECISE, [ClipRange(60, 75, 1)]),     # 正確モード
    (_info(in_progress=False), CutMode.FAST, [ClipRange(60, 75, 1)]),  # 終わったアーカイブ
    (_info(), CutMode.FAST, []),                             # 全体（切らない）
])
def test_no_live_warning_otherwise(tmp_path, monkeypatch, info, mode, ranges):
    r = _run(tmp_path, monkeypatch, info, mode, ranges)
    assert pipeline.LIVE_FAST_WARNING not in r.warnings


@pytest.mark.parametrize("in_progress, expected", [(True, (0.0, 11525.0)), (False, None)])
def test_whole_chat_of_live_vod_is_cached_as_span(tmp_path, monkeypatch, in_progress, expected):
    # 配信中は「全体」ではなく「読み込んだ時点まで」として取る（配信が進んだら取り直せるように）
    seen = {}

    def fake_get(self, provider, info, span, *a, **k):
        seen["span"] = span
        raise ChatUnavailable("stop")

    monkeypatch.setattr(pipeline.ChatCache, "get", fake_get)
    _run(tmp_path, monkeypatch, _info(in_progress), CutMode.PRECISE, [], save_chat=True)
    assert seen["span"] == expected


# --- 画面 ---

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def window(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for k in ("CLIPDL_CONFIG_DIR", "CLIPDL_CACHE_DIR", "CLIPDL_DATA_DIR", "CLIPDL_LOG_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k))
    from clipdl.core.settings import Settings
    from clipdl.gui.main_window import MainWindow
    s = Settings()
    s.cut_mode = "fast"
    w = MainWindow(s)
    w._fetch_timer.timeout.disconnect()
    w._info_url = "https://www.twitch.tv/videos/1"
    yield w
    w.bridge.shutdown()
    w.deleteLater()
    app.processEvents()


def _saved_cut_mode():
    from clipdl.core.settings import Settings
    return Settings.load().cut_mode


def test_live_vod_shows_until_and_warning_and_selects_precise(window):
    w = window
    w._set_info(_info())
    assert w.chip_labels[0].text() == "配信中・3時間12分の時点まで"
    assert not w.msg.isHidden() and "正確" in w.msg.text.text()
    assert w.cut.currentData() == "precise"
    w._settings_changed()                                   # 他の設定を変えても
    assert _saved_cut_mode() == "fast"                      # 保存している設定は変わらない
    spec = w._make_spec(w._info_url, [], w.info)
    assert spec.download.cut_mode == CutMode.PRECISE


def test_choosing_fast_again_on_live_vod_is_respected(window):
    w = window
    w._set_info(_info())
    w.cut.setCurrentIndex(w.cut.findData("fast"))           # 自分で高速を選び直す
    assert _saved_cut_mode() == "fast"
    assert w._make_spec(w._info_url, [], w.info).download.cut_mode == CutMode.FAST
    w._set_info(_info())                                    # 読み込み直すとまた正確を選ぶ
    assert w.cut.currentData() == "precise"


def test_normal_video_after_live_vod_restores_setting(window):
    w = window
    w._set_info(_info())
    w._set_info(_info(in_progress=False))
    assert w.cut.currentData() == "fast"
    assert w.chip_labels[0].text() == "3:12:05" or "配信中" not in w.chip_labels[0].text()


def test_live_vod_under_an_hour_shows_minutes(window):
    w = window
    w._set_info(_info(duration=25 * 60 + 40))
    assert w.chip_labels[0].text() == "配信中・25分の時点まで"
