"""Every call to an outside website or API starts here, so they all carry the same name and limits.

The services (OpenAlex, Europe PMC, Gmail, OpenAI, Turnstile, downloads) keep their own classes and
rules. Only how a connection is opened lives here.
"""
import httpx

from research_helper import config

USER_AGENT = "ResearchHelper/1.0 (systematic review data requests)"
TIMEOUT = httpx.Timeout(60.0, connect=15.0)
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def _options(timeout, headers, options):
    return {"timeout": timeout, "headers": {"User-Agent": USER_AGENT} | (headers or {})} | options


def client(timeout=TIMEOUT, headers=None, **options):
    """A connection for code that waits for the answer (sources, Gmail, downloads)."""
    return httpx.Client(**_options(timeout, headers, options))


def async_client(timeout=TIMEOUT, headers=None, **options):
    """A connection for async code (the model calls, Turnstile)."""
    return httpx.AsyncClient(**_options(timeout, headers, options))


async def turnstile_ok(token, ip):
    """Ask Cloudflare whether the sign-up or login form was filled in by a person."""
    if not config.TURNSTILE_SECRET:
        return False
    try:
        async with async_client(timeout=10) as connection:
            result = await connection.post(TURNSTILE_URL,
                                           data={"secret": config.TURNSTILE_SECRET, "response": token, "remoteip": ip})
        return result.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        return False
