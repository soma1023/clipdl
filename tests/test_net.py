"""HTTPS 接続の共通処理（証明書の確かめ方）。"""
import ssl
from pathlib import Path

import certifi

from clipdl.core import net


def _subjects(ctx: ssl.SSLContext) -> set:
    return {tuple(tuple(x) for x in c["subject"]) for c in ctx.get_ca_certs()}


def test_context_verifies_certificates():
    ctx = net.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_context_includes_certifi_roots():
    # certifi の一覧だけで作ったものが、共通の設定にすべて含まれている
    only_certifi = ssl.create_default_context(cafile=certifi.where())
    assert _subjects(only_certifi) <= _subjects(net.ssl_context())


def test_context_works_without_certifi(monkeypatch):
    # certifi が読めなくても、Windows の証明書ストアだけで続ける
    monkeypatch.setattr(certifi, "where", lambda: str(Path("does-not-exist.pem")))
    net.ssl_context.cache_clear()
    try:
        ctx = net.ssl_context()
        assert ctx.verify_mode == ssl.CERT_REQUIRED
    finally:
        net.ssl_context.cache_clear()


def test_urlopen_passes_context(monkeypatch):
    seen = {}
    monkeypatch.setattr(net.urllib.request, "urlopen",
                        lambda req, timeout, context: seen.update(timeout=timeout, context=context) or "ok")
    assert net.urlopen("https://example.invalid/", timeout=7) == "ok"
    assert seen == {"timeout": 7, "context": net.ssl_context()}
