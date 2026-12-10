"""Minimal client for the Google Maps Routes API (computeRoutes).

Uses only the Python standard library so the Lambda zip needs no
third-party packages.

Docs: https://developers.google.com/maps/documentation/routes/compute_route_directions
"""

import json
import urllib.error
import urllib.request

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"

# Only ask for the fields we use: a smaller field mask is faster, and
# Google bills by the most expensive field requested.
FIELD_MASK = ",".join(
    [
        "routes.duration",
        "routes.staticDuration",
        "routes.distanceMeters",
        "routes.description",
    ]
)

# Live traffic is only supported for these travel modes.
TRAFFIC_MODES = {"DRIVE", "TWO_WHEELER"}
VALID_MODES = TRAFFIC_MODES | {"WALK", "BICYCLE", "TRANSIT"}


class RoutesError(Exception):
    """Base class for errors talking to the Routes API."""


class PlaceNotFound(RoutesError):
    """Google could not turn an address into a location, or found no route."""


class AuthError(RoutesError):
    """The API key is missing, invalid, or not allowed to call the Routes API."""


class QuotaExceeded(RoutesError):
    """The key's request quota (for example the demo key's daily limit) is used up."""


class Route:
    def __init__(self, duration_s, static_duration_s, distance_m, description):
        self.duration_s = duration_s
        self.static_duration_s = static_duration_s
        self.distance_m = distance_m
        self.description = description

    @property
    def traffic_delay_s(self):
        if self.static_duration_s is None:
            return 0
        return max(0, self.duration_s - self.static_duration_s)


def _seconds(value):
    """Routes API durations are strings such as "1234s"."""
    if value is None:
        return None
    return int(float(str(value).rstrip("s")))


def build_request(origin, destination, travel_mode="DRIVE", region_code=None, language_code=None):
    travel_mode = (travel_mode or "DRIVE").upper()
    if travel_mode not in VALID_MODES:
        raise ValueError("Unsupported travel mode: %s" % travel_mode)
    body = {
        "origin": {"address": origin},
        "destination": {"address": destination},
        "travelMode": travel_mode,
    }
    if travel_mode in TRAFFIC_MODES:
        body["routingPreference"] = "TRAFFIC_AWARE"
    if region_code:
        body["regionCode"] = region_code.lower()
    if language_code:
        body["languageCode"] = language_code
    return body


def compute_route(api_key, origin, destination, travel_mode="DRIVE",
                  region_code=None, language_code=None, timeout=6, opener=None):
    """Return the best Route from origin to destination.

    Raises PlaceNotFound, AuthError or RoutesError.
    """
    if not api_key:
        raise AuthError("No Google Maps API key configured")

    body = build_request(origin, destination, travel_mode, region_code, language_code)
    req = urllib.request.Request(
        ROUTES_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": FIELD_MASK,
        },
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as err:
        detail, reasons = _error_details(err)
        if err.code in (401, 403) or any(r.startswith("API_KEY") for r in reasons) \
                or "api key" in detail.lower():
            raise AuthError(detail)
        if err.code == 429:
            raise QuotaExceeded(detail)
        if err.code in (400, 404) and _looks_like_bad_place(detail):
            raise PlaceNotFound(detail)
        raise RoutesError("HTTP %s: %s" % (err.code, detail))
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise RoutesError("Network error: %s" % err)

    routes = data.get("routes") or []
    if not routes:
        raise PlaceNotFound("No route found")
    r = routes[0]
    return Route(
        duration_s=_seconds(r.get("duration")) or 0,
        static_duration_s=_seconds(r.get("staticDuration")),
        distance_m=int(r.get("distanceMeters") or 0),
        description=r.get("description") or "",
    )


def _error_details(err):
    """Return (message, [ErrorInfo reasons]) from a Google API error body."""
    try:
        error = json.loads(err.read().decode("utf-8")).get("error", {})
    except Exception:
        return str(err), []
    reasons = [d.get("reason", "") for d in error.get("details", []) if isinstance(d, dict)]
    return error.get("message") or str(err), reasons


def _looks_like_bad_place(message):
    text = (message or "").lower()
    return any(word in text for word in ("geocod", "address", "not found", "waypoint", "location"))
