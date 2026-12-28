"""Shared fixtures: every test that needs the app gets a fresh one, on its own empty state folder."""
import sys
from pathlib import Path

import httpx
import pytest

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))

ENV = {
    "PROWLARR_URL": "http://x", "PROWLARR_API_KEY": "k", "QBIT_URL": "http://x", "QBIT_USER": "u",
    "QBIT_PASSWORD": "p", "KAVITA_URL": "http://x", "KAVITA_API_KEY": "k", "LIRE_PASSWORD": "boot-pass",
    "SESSION_SECRET": "s" * 64,
}
PURE = {"parse", "pack"}  # no state and no settings read at import: safe to keep between tests


def fresh_app(monkeypatch, state_dir, **env):
    """Import the app anew with this environment: modules read their settings at import and keep state."""
    for key, value in {**ENV, "STATE_DIR": str(state_dir), **env}.items():
        monkeypatch.setenv(key, str(value))
    for name, mod in list(sys.modules.items()):
        if name not in PURE and Path(getattr(mod, "__file__", None) or "/").parent == APP:
            del sys.modules[name]
    import main  # noqa: PLC0415
    main.bootstrap_admin()
    main.recall_hashes()  # parse is kept between tests: it must not remember those of another
    return main


@pytest.fixture(autouse=True)
def no_newsagents(monkeypatch):
    """No test reads the newsagents' lists: every httpx client answers for them as if they were down."""
    real = httpx.AsyncClient.send

    async def send(self, request, **kw):
        if request.url.host.endswith(("journaux.fr", "newsstand.co.uk")):
            raise httpx.ConnectError("no network in tests", request=request)
        return await real(self, request, **kw)
    monkeypatch.setattr(httpx.AsyncClient, "send", send)


@pytest.fixture()
def app_module(tmp_path, monkeypatch):
    return fresh_app(monkeypatch, tmp_path)
