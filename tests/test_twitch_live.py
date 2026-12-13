"""配信中の Twitch アーカイブ（作成中の VOD）の扱い。"""
import copy
from pathlib import Path

import pytest

from clipdl.core.twitch_live import freeze_playlist, is_inprogress_vod, snapshot

URL = "https://cdn.example/abc/chunked/index-dvr.m3u8"

LIVE_M3U8 = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:EVENT
#EXT-X-TWITCH-TOTAL-SECS:25.500
#EXTINF:10.000,
0.ts
#EXTINF:10.000,
1.ts
#EXTINF:5.500,
https://other.example/2.ts

"""


# --- is_inprogress_vod ---

@pytest.mark.parametrize("info, expected", [
    ({"extractor_key": "TwitchVod", "is_live": True}, True),
    ({"extractor_key": "TwitchVod", "live_status": "is_live"}, True),
    ({"extractor": "twitch:vod", "is_live": True}, True),           # extractor_key が無いとき
    ({"extractor_key": "TwitchVod", "is_live": False, "live_status": "not_live"}, False),  # 終わった VOD
    ({"extractor_key": "TwitchStream", "is_live": True}, False),     # チャンネルのライブ
    ({"extractor_key": "Youtube", "is_live": True}, False),
    ({}, False),
])
def test_is_inprogress_vod(info, expected):
    assert is_inprogress_vod(info) is expected


# --- freeze_playlist ---

def test_freeze_makes_segment_urls_absolute():
    body, _ = freeze_playlist(LIVE_M3U8, URL)
    lines = body.splitlines()
    assert "https://cdn.example/abc/chunked/0.ts" in lines
    assert "https://cdn.example/abc/chunked/1.ts" in lines
    assert "https://other.example/2.ts" in lines   # 元から絶対 URL のものはそのまま
    assert "0.ts" not in lines


def test_freeze_marks_playlist_as_finished_vod():
    body, _ = freeze_playlist(LIVE_M3U8, URL)
    lines = body.splitlines()
    assert "#EXT-X-PLAYLIST-TYPE:VOD" in lines
    assert "#EXT-X-PLAYLIST-TYPE:EVENT" not in lines
    assert lines[-1] == "#EXT-X-ENDLIST"            # 末尾の空行を飛ばして最後に付く
    assert body.endswith("\n")


def test_freeze_does_not_duplicate_endlist():
    body, _ = freeze_playlist(LIVE_M3U8 + "#EXT-X-ENDLIST\n", URL)
    assert body.splitlines().count("#EXT-X-ENDLIST") == 1


def test_freeze_length_from_twitch_total():
    _, total = freeze_playlist(LIVE_M3U8, URL)
    assert total == pytest.approx(25.5)


def test_freeze_length_falls_back_to_extinf_sum():
    text = "\n".join(l for l in LIVE_M3U8.splitlines() if "TWITCH-TOTAL" not in l)
    _, total = freeze_playlist(text, URL)
    assert total == pytest.approx(25.5)


# --- snapshot ---

def _raw():
    return {
        "extractor_key": "TwitchVod", "is_live": True, "live_status": "is_live", "duration": None,
        "formats": [
            {"format_id": "720p", "protocol": "m3u8_native", "url": URL, "manifest_url": "https://m/master.m3u8"},
            {"format_id": "720p-dup", "protocol": "m3u8", "url": URL},
            {"format_id": "audio", "protocol": "m3u8_native", "url": "https://cdn.example/abc/audio_only/index-dvr.m3u8"},
            {"format_id": "thumb", "protocol": "https", "url": "https://cdn.example/thumb.jpg"},
        ],
    }


def test_snapshot_replaces_formats_with_frozen_copies(tmp_path):
    fetched = []

    def fetch(u):
        fetched.append(u)
        return LIVE_M3U8

    raw = _raw()
    before = copy.deepcopy(raw)
    info, folder = snapshot(raw, fetch, folder=tmp_path / "live")

    assert raw == before                                 # 元の情報は書き換えない
    assert folder == tmp_path / "live"
    assert sorted(fetched) == sorted({URL, "https://cdn.example/abc/audio_only/index-dvr.m3u8"})  # 同じ URL は 1 回だけ取る

    fmts = {f["format_id"]: f for f in info["formats"]}
    for fid in ("720p", "720p-dup", "audio"):
        u = fmts[fid]["url"]
        assert u.startswith("file:")
        assert "manifest_url" not in fmts[fid]
    assert fmts["thumb"]["url"] == "https://cdn.example/thumb.jpg"   # m3u8 以外はそのまま

    files = sorted(p.name for p in folder.iterdir())
    assert len(files) == 3
    text = (folder / files[0]).read_text(encoding="utf-8")
    assert "#EXT-X-ENDLIST" in text and "https://cdn.example/abc/chunked/0.ts" in text


def test_snapshot_marks_info_as_finished(tmp_path):
    info, _ = snapshot(_raw(), lambda u: LIVE_M3U8, folder=tmp_path)
    assert info["is_live"] is False
    assert info["was_live"] is True
    assert info["live_status"] == "was_live"
    assert info["duration"] == pytest.approx(25.5)
    assert not is_inprogress_vod(info)


def test_snapshot_file_urls_point_to_saved_files(tmp_path):
    info, _ = snapshot(_raw(), lambda u: LIVE_M3U8, folder=tmp_path)
    from urllib.request import url2pathname
    from urllib.parse import urlparse
    for f in info["formats"]:
        if f["url"].startswith("file:"):
            assert Path(url2pathname(urlparse(f["url"]).path)).is_file()


def test_snapshot_without_m3u8_raises(tmp_path):
    raw = {"extractor_key": "TwitchVod", "is_live": True,
           "formats": [{"format_id": "x", "protocol": "https", "url": "https://a/b.mp4"}]}
    with pytest.raises(ValueError):
        snapshot(raw, lambda u: "", folder=tmp_path)
