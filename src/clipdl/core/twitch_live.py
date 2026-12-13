"""配信中の Twitch アーカイブ（作成中の VOD）を「その時点までの動画」として扱う。

Twitch は配信中でもアーカイブ（twitch.tv/videos/…）を作り始めており、yt-dlp はそれを
is_live=True として返す。そのまま渡すと yt-dlp が「ライブ」として扱い、範囲指定を無視して
頭から全部取りにいく（終わらない）。

そこで、ダウンロードの直前に各画質の目次（m3u8）をその時点で取得し、
・断片の URL を絶対 URL に直す
・末尾に #EXT-X-ENDLIST を付け、種類を VOD にする（= 完結した動画として扱わせる）
ようにした写しを一時フォルダに保存し、yt-dlp にはその写し（file: URL）を渡す。
配信が進んだあとに同じ URL で取り直せば、そのときまでの分が取れる。
"""
from __future__ import annotations

import copy
import logging
import re
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

# file: の写しから https の断片を読みにいけるよう、ffmpeg に許可するプロトコル
FFMPEG_INPUT_ARGS = ["-protocol_whitelist", "file,http,https,tcp,tls,crypto"]

_TOTAL_RE = re.compile(r"#EXT-X-TWITCH-TOTAL-SECS:([\d.]+)")
_EXTINF_RE = re.compile(r"#EXTINF:([\d.]+)")


def is_inprogress_vod(info: dict[str, Any]) -> bool:
    """配信中の Twitch アーカイブか（チャンネルのライブ URL は対象外）。"""
    key = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    if "twitch" not in key or "vod" not in key:
        return False
    return bool(info.get("is_live")) or info.get("live_status") == "is_live"


def freeze_playlist(text: str, playlist_url: str) -> tuple[str, float]:
    """目次を「完結した VOD」に書き換える。戻り値は (書き換えた目次, その時点の長さ秒)。"""
    out: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            s = urllib.parse.urljoin(playlist_url, s)
        elif s.startswith("#EXT-X-PLAYLIST-TYPE:"):
            s = "#EXT-X-PLAYLIST-TYPE:VOD"
        out.append(s)
    while out and not out[-1]:
        out.pop()
    if "#EXT-X-ENDLIST" not in out:
        out.append("#EXT-X-ENDLIST")
    m = _TOTAL_RE.search(text)
    total = float(m.group(1)) if m else sum(float(x) for x in _EXTINF_RE.findall(text))
    return "\n".join(out) + "\n", total


def snapshot(raw: dict[str, Any], fetch: Callable[[str], str], folder: Path | None = None) -> tuple[dict, Path]:
    """配信中アーカイブの情報を、今の時点までの完結した動画の情報に置き換えた写しを返す。

    fetch は URL を受け取って本文（文字列）を返す関数（yt-dlp の urlopen を使う想定）。
    戻り値の 2 つ目は写しを置いた一時フォルダ（使い終わったら消してよい）。
    """
    folder = folder or Path(tempfile.gettempdir()) / f"clipdl-live-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    info = copy.deepcopy(raw)
    texts: dict[str, tuple[str, float]] = {}
    longest = 0.0
    for i, f in enumerate(info.get("formats") or []):
        url = f.get("url")
        if not url or not str(f.get("protocol") or "").startswith("m3u8"):
            continue
        if url not in texts:
            texts[url] = freeze_playlist(fetch(url), url)
        body, total = texts[url]
        p = folder / f"f{i:02d}.m3u8"
        p.write_text(body, encoding="utf-8")
        f["url"] = p.resolve().as_uri()
        f.pop("manifest_url", None)
        longest = max(longest, total)
    if not texts:
        raise ValueError("配信中アーカイブの目次（m3u8）が見つかりません")
    info["is_live"] = False
    info["was_live"] = True
    info["live_status"] = "was_live"
    if longest:
        info["duration"] = longest
    log.info("配信中アーカイブの目次を固定しました（%d 画質・%.0f 秒時点）", len(texts), longest)
    return info, folder
