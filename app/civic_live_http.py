"""Small, fixed-source HTTP reads; errors never expose keyed request URLs."""

import json

import httpx

MAX_RESPONSE_BYTES = 2_000_000
ERRORS = {
    "unavailable": "The source could not be checked. Saved data was kept.",
    "key_required": "A free Census API key must be configured privately.",
    "invalid_response": "The source response did not pass validation. "
    "Saved data was kept.",
    "rate_limited": "The source asked us to wait. Saved data was kept.",
}


class LiveSourceError(ValueError):
    """Only allowlisted, safe explanations may enter public refresh status."""

    def __init__(self, code="unavailable", *, status_code=None):
        self.code = code if code in ERRORS else "unavailable"
        self.status_code = status_code
        super().__init__(ERRORS[self.code])


def fetch_json(url, *, params=None, client=None):
    """Read one bounded JSON response without redirects or automatic retries."""
    if client is None:
        with httpx.Client(
            timeout=httpx.Timeout(15, connect=5),
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "NewarkCivicPulse/1.0 (https://civic.lwdgyasteri.com)",
                "Accept": "application/json",
            },
        ) as source:
            return fetch_json(url, params=params, client=source)
    try:
        with client.stream(
            "GET", url, params=params, follow_redirects=False
        ) as response:
            if response.status_code in (301, 302, 303, 307, 308):
                if (
                    response.headers.get("location", "")
                    == "https://api.census.gov/data/missing_key.html"
                ):
                    raise LiveSourceError(
                        "key_required", status_code=response.status_code
                    )
                raise LiveSourceError(status_code=response.status_code)
            if response.status_code == 429:
                raise LiveSourceError("rate_limited", status_code=429)
            if response.status_code != 200:
                raise LiveSourceError(status_code=response.status_code)
            if "json" not in response.headers.get("content-type", "").lower():
                raise LiveSourceError("invalid_response")
            body = bytearray()
            for block in response.iter_bytes():
                body.extend(block)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise LiveSourceError("invalid_response")
            return json.loads(body)
    except (httpx.HTTPError, UnicodeError, json.JSONDecodeError):
        raise LiveSourceError() from None
