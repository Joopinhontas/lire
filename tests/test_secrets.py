import asyncio
import logging
import sys

import httpx

from test_auth import app_module  # noqa: F401  (fixture)

KEY = "kavita-secret-key-0123456789"


def kavita_with(main, handler):
    main.svc.KAVITA_KEY = KEY
    kavita = main.svc.Kavita()
    kavita.client = httpx.AsyncClient(base_url="http://kavita.test/api", transport=httpx.MockTransport(handler))
    return kavita


def test_kavita_key_travels_in_a_header_never_in_the_url(app_module, caplog):  # noqa: F811
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path.endswith("/image/series-cover"):
            return httpx.Response(200, content=b"png", headers={"content-type": "image/png"})
        return httpx.Response(200, json=[{"id": 4, "name": "Mangas"}])

    kavita = kavita_with(app_module, handler)

    async def calls():
        return await kavita.library("Mangas"), await kavita.cover(7)

    with caplog.at_level(logging.DEBUG):
        assert asyncio.run(calls()) == (4, (b"png", "image/png"))
    assert len(seen) == 2 and all(r.headers["x-api-key"] == KEY for r in seen)
    assert all(KEY not in str(r.url) for r in seen)
    assert KEY not in caplog.text
    assert logging.getLogger("httpx").level == logging.WARNING


def test_older_kavita_falls_back_to_a_session_token(app_module):  # noqa: F811
    def handler(request):
        if request.url.path.endswith("/Plugin/authenticate"):
            return httpx.Response(200, json={"token": "jwt"})
        if request.headers.get("authorization") == "Bearer jwt":
            return httpx.Response(200, json=[{"id": 4, "name": "Mangas"}])
        return httpx.Response(401)

    kavita = kavita_with(app_module, handler)
    assert asyncio.run(kavita.library("Mangas")) == 4 and kavita.legacy


def test_log_filter_redacts_keys_and_tracebacks(app_module):  # noqa: F811
    redact = app_module.RedactSecrets([KEY, "short"])
    record = logging.LogRecord("lire", logging.WARNING, __file__, 1, "kavita: %s",
                               (f"401 for url 'http://k/x?apiKey={KEY}&a=1'",), None)
    assert redact.filter(record) and KEY not in record.getMessage() and "&a=1" in record.getMessage()
    try:
        raise RuntimeError(f"boom http://k/api/Plugin/authenticate?apiKey=other-key-value&pluginName=lire {KEY}")
    except RuntimeError:
        record = logging.LogRecord("lire", logging.ERROR, __file__, 1, "loop", (), sys.exc_info())
    redact.filter(record)
    out = logging.Formatter().format(record)
    assert KEY not in out and "other-key-value" not in out and "pluginName=lire" in out
    assert redact.clean("a short word") == "a short word"
