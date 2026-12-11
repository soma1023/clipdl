"""HTTPS 接続の共通処理。

証明書は「Windows の証明書ストア」と「certifi（yt-dlp と同じ同梱の一覧）」の両方で確かめる。
Python 標準のままだと、中間証明書が足りない環境やウイルス対策ソフトが通信を検査している環境で
CERTIFICATE_VERIFY_FAILED になることがある（yt-dlp は certifi を使うので通る）。
証明書の検証そのものは常に行う。
"""
from __future__ import annotations

import functools
import logging
import ssl
import urllib.request

log = logging.getLogger(__name__)


@functools.lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()  # Windows の証明書ストアを読み込む
    try:
        import certifi

        ctx.load_verify_locations(cafile=certifi.where())
    except Exception as e:  # certifi が無い・読めないときは Windows の証明書ストアだけで続ける
        log.info("certifi の証明書を読み込めませんでした: %s", e)
    return ctx


def urlopen(req: urllib.request.Request | str, timeout: float):
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())
