"""What another service answered, told apart: it does not answer, or it answered something else than its API.

A sign-in page in front of a service, a wrong port or an empty body all come as "200 OK": reading them as JSON used to
end in a bare 500. Every HTTP client made with `HOOKS` (or `API_HOOKS`) turns that into BadAnswer, an httpx error like the others."""
import time
from email.utils import parsedate_to_datetime

import httpx

from i18n import tr


class BadAnswer(httpx.HTTPError):
    """The service answered with success, but with something else than its API."""

    def __init__(self, message, request=None):
        super().__init__(message)
        if request is not None:
            self.request = request


class Answer(httpx.Response):
    """A response whose unreadable JSON is a service error (BadAnswer), not a ValueError nobody expects."""

    def json(self, **kw):
        try:
            return super().json(**kw)
        except ValueError as exc:  # JSONDecodeError, UnicodeDecodeError
            raise BadAnswer(f"no JSON from {self.request.url.host}", request=self.request) from exc


async def _checked(response):
    response.__class__ = Answer


async def _no_page(response):
    """For the APIs that never answer a web page: calls whose body nobody reads must not pass for done."""
    if response.is_success and "html" in response.headers.get("content-type", ""):
        await response.aread()
        if response.content[:200].lstrip().startswith(b"<"):
            raise BadAnswer(f"a web page from {response.request.url.host}", request=response.request)


def expect(answer, field):
    """The field of an answer that only the service itself gives."""
    if not isinstance(answer, dict) or not answer.get(field):
        raise BadAnswer(f"no {field}")
    return answer[field]


HOOKS = {"response": [_checked]}
API_HOOKS = {"response": [_checked, _no_page]}  # download clients and readers
PUBLIC = {"graphql.anilist.co": "AniList", "api.mangadex.org": "MangaDex", "openlibrary.org": "Open Library"}


def answered(exc) -> bool:
    """True when the service did answer: "it is not answering" would be the wrong thing to say."""
    return isinstance(exc, (httpx.HTTPStatusError, BadAnswer))


def why(exc) -> str:
    """The reason of a failed request in a few words, to follow a colon."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if exc.response.is_redirect:  # a sign-in page in front of the service sends there
            return tr("why_page")
        return tr("why_limited" if code == 429 else "why_refused" if code in (401, 403) else "why_http", code=code)
    if isinstance(exc, BadAnswer):
        return tr("why_refused", code=401) if str(exc) == "key_refused" else tr("why_page")
    if isinstance(exc, httpx.TimeoutException):
        return tr("why_timeout")
    if isinstance(exc, httpx.ConnectError):
        return tr("why_unreachable")
    if isinstance(exc, httpx.TransportError):
        return tr("why_cut")
    return str(exc) or exc.__class__.__name__


def brief(exc) -> str:
    """The same for a technical message: the class of a connection failure, the words of an answer."""
    return why(exc) if answered(exc) else exc.__class__.__name__


def public(exc) -> str:
    """The name of the public catalogue that failed, "" when it is one of the owner's services."""
    try:
        return PUBLIC.get(exc.request.url.host, "")
    except (RuntimeError, AttributeError):  # raised without its request
        return ""


def retry_after(response) -> float | None:
    """Seconds asked for by Retry-After (a number or a date), None when it does not say."""
    value = response.headers.get("retry-after", "").strip()
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError):
        return None
