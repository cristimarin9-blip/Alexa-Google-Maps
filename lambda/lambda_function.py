"""Alexa skill: travel times from Google Maps (Routes API).

Settings come from environment variables (own AWS Lambda) or, for
Alexa-hosted skills, from settings.json next to this file. Environment
variables win when both are set.
  GOOGLE_MAPS_API_KEY  required  Google Maps API key (Maps Demo Key or your own).
  WORK_ADDRESS         optional  Work address, for "how is my commute".
  HOME_ADDRESS         optional  Home address. Used when the Alexa device
                                 address is unavailable.
  REGION_CODE          optional  Two-letter country (GB, US...) to help Google
                                 resolve ambiguous place names.
  TRAVEL_MODE          optional  DRIVE (default), TWO_WHEELER, WALK, BICYCLE, TRANSIT.
  UNITS                optional  IMPERIAL or METRIC. Default: IMPERIAL for
                                 GB/US/LR/MM, METRIC elsewhere.
  SKILL_ID             optional  Your skill ID; requests from other skills are rejected.
"""

import json
import logging
import os
import urllib.error
import urllib.request

import google_routes

logger = logging.getLogger()
logger.setLevel(logging.INFO)

ADDRESS_PERMISSION = "read::alexa:device:all:address"
CARD_TITLE = "Google Maps"
HELP_TEXT = (
    "You can ask how long it takes to get to a place, for directions from one "
    "place to another, or how your commute is. What would you like to know?"
)
IMPERIAL_REGIONS = {"GB", "US", "LR", "MM"}
SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")
_settings_cache = {}


def _file_settings():
    if "data" not in _settings_cache:
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                data = json.load(f)
            _settings_cache["data"] = data if isinstance(data, dict) else {}
        except FileNotFoundError:
            _settings_cache["data"] = {}
        except (OSError, ValueError) as err:
            logger.error("Could not read settings.json: %s", err)
            _settings_cache["data"] = {}
    return _settings_cache["data"]


def get_setting(name):
    """Return a setting from the environment, else settings.json; blank means unset."""
    value = os.environ.get(name)
    if value is None or not str(value).strip():
        value = _file_settings().get(name)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


class SkillIdMismatch(Exception):
    pass


# --------------- Entry point ------------------

def lambda_handler(event, context):
    _verify_skill_id(event)
    request = event.get("request", {})
    req_type = request.get("type")

    if req_type == "LaunchRequest":
        return ask("Welcome to Google Maps. " + HELP_TEXT, HELP_TEXT)
    if req_type == "IntentRequest":
        return on_intent(event)
    if req_type == "SessionEndedRequest":
        return build_response({})
    return build_response({})


def _verify_skill_id(event):
    expected = get_setting("SKILL_ID")
    if not expected:
        return
    app_id = (
        event.get("context", {}).get("System", {}).get("application", {}).get("applicationId")
        or event.get("session", {}).get("application", {}).get("applicationId")
    )
    if app_id != expected:
        raise SkillIdMismatch("Request from an unexpected skill")


def on_intent(event):
    intent = event["request"]["intent"]
    name = intent["name"]
    handlers = {
        "GetDirectionsTo": directions_to,
        "GetDirectionsFromTo": directions_from_to,
        "GetCommuteToWork": commute_to_work,
        "GetCommuteFromWork": commute_from_work,
        "AMAZON.HelpIntent": lambda e: ask(HELP_TEXT, HELP_TEXT),
        "AMAZON.FallbackIntent": lambda e: ask(
            "Sorry, I didn't get that. " + HELP_TEXT, HELP_TEXT),
        "AMAZON.CancelIntent": lambda e: tell("Goodbye."),
        "AMAZON.StopIntent": lambda e: tell("Goodbye."),
        "AMAZON.NavigateHomeIntent": lambda e: ask(HELP_TEXT, HELP_TEXT),
    }
    handler = handlers.get(name)
    if handler is None:
        return ask("Sorry, I can't help with that. " + HELP_TEXT, HELP_TEXT)
    return handler(event)


# --------------- Intent handlers ------------------

def directions_to(event):
    destination = slot_value(event, "destination")
    if not destination:
        return ask("Where do you want to go?", "Tell me a place, for example: how long to get to Coventry.")
    origin, country = device_or_home_address(event)
    if not origin:
        return permission_needed()
    return travel_time(origin, destination, country, origin_name="here")


def directions_from_to(event):
    origin = slot_value(event, "origin")
    destination = slot_value(event, "destination")
    if not origin or not destination:
        return ask(
            "Sorry, I need both a starting point and a destination. Where are you going from and to?",
            "For example: directions from London to Glasgow.",
        )
    return travel_time(origin, destination, None)


def commute_to_work(event):
    work = get_setting("WORK_ADDRESS")
    if not work:
        return tell("I don't know your work address. Add WORK_ADDRESS to the skill's settings.")
    home, country = device_or_home_address(event)
    if not home:
        return permission_needed()
    return travel_time(home, work, country, origin_name="home", destination_name="work")


def commute_from_work(event):
    work = get_setting("WORK_ADDRESS")
    if not work:
        return tell("I don't know your work address. Add WORK_ADDRESS to the skill's settings.")
    home, country = device_or_home_address(event)
    if not home:
        return permission_needed()
    return travel_time(work, home, country, origin_name="work", destination_name="home")


# --------------- Core ------------------

def travel_time(origin, destination, country, origin_name=None, destination_name=None):
    region = get_setting("REGION_CODE") or country
    mode = (get_setting("TRAVEL_MODE") or "DRIVE").upper()
    try:
        route = google_routes.compute_route(
            get_setting("GOOGLE_MAPS_API_KEY"),
            origin,
            destination,
            travel_mode=mode,
            region_code=region,
            language_code=get_setting("LANGUAGE_CODE"),
        )
    except google_routes.PlaceNotFound:
        place = destination_name or destination
        return ask(
            "Sorry, I couldn't find a route to %s. Could you be more specific?" % place,
            "Try including the town or postcode.",
        )
    except google_routes.AuthError as err:
        logger.error("Google Maps auth error: %s", err)
        return tell(
            "Google Maps rejected the request. Check that the API key is set "
            "and that the Routes API is enabled for it."
        )
    except google_routes.QuotaExceeded as err:
        logger.warning("Google Maps quota exceeded: %s", err)
        return tell(
            "Sorry, the Google Maps daily limit for this skill has been reached. "
            "Please try again tomorrow."
        )
    except google_routes.RoutesError as err:
        logger.error("Google Maps error: %s", err)
        return tell("Sorry, I couldn't reach Google Maps just now. Please try again later.")

    return tell(describe_route(route, origin_name or origin, destination_name or destination,
                               mode, units_for(region)))


def describe_route(route, origin_name, destination_name, mode="DRIVE", units="IMPERIAL"):
    if origin_name == "here":
        speech = "Right now, it takes %s to get to %s" % (spoken_duration(route.duration_s), destination_name)
    else:
        speech = "Right now, it takes %s to get from %s to %s" % (
            spoken_duration(route.duration_s), origin_name, destination_name)
    if route.description:
        speech += ", via %s" % route.description
    speech += ". "
    if route.distance_m:
        speech += "It's %s. " % spoken_distance(route.distance_m, units)
    if mode in google_routes.TRAFFIC_MODES:
        delay = route.traffic_delay_s
        if delay >= 120:
            speech += "Traffic is adding about %s." % spoken_duration(delay)
        else:
            speech += "Traffic is light."
    return speech.strip()


def spoken_duration(seconds):
    minutes = max(1, int(round(seconds / 60.0)))
    hours, mins = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append("%d hour%s" % (hours, "" if hours == 1 else "s"))
    if mins:
        parts.append("%d minute%s" % (mins, "" if mins == 1 else "s"))
    return " and ".join(parts)


def spoken_distance(meters, units="IMPERIAL"):
    if units == "METRIC":
        km = meters / 1000.0
        if km < 10:
            return "%s kilometres" % _trim(round(km, 1))
        return "%d kilometres" % round(km)
    miles = meters / 1609.344
    if miles < 10:
        value = _trim(round(miles, 1))
        return "%s mile%s" % (value, "" if value == "1" else "s")
    return "%d miles" % round(miles)


def _trim(number):
    text = ("%.1f" % number).rstrip("0").rstrip(".")
    return text


def units_for(region):
    configured = (get_setting("UNITS") or "").upper()
    if configured in ("IMPERIAL", "METRIC"):
        return configured
    if not region or region.upper() in IMPERIAL_REGIONS:
        return "IMPERIAL"
    return "METRIC"


# --------------- Alexa helpers ------------------

def slot_value(event, name):
    slots = event["request"]["intent"].get("slots") or {}
    value = (slots.get(name) or {}).get("value")
    return value.strip() if value else None


def device_or_home_address(event):
    """Return (address, country_code). Tries the Alexa device address first,
    then HOME_ADDRESS. Returns (None, None) when neither is available."""
    address, country = fetch_device_address(event)
    if address:
        return address, country
    home = get_setting("HOME_ADDRESS")
    if home:
        return home, None
    return None, None


def fetch_device_address(event, opener=None):
    system = event.get("context", {}).get("System", {})
    token = system.get("apiAccessToken")
    endpoint = system.get("apiEndpoint")
    device_id = system.get("device", {}).get("deviceId")
    if not (token and endpoint and device_id):
        return None, None
    url = "%s/v1/devices/%s/settings/address" % (endpoint, device_id)
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(req, timeout=3) as resp:
            if resp.status == 204:
                return None, None
            data = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as err:
        # 403 means the user hasn't granted the address permission.
        logger.info("Device address unavailable (HTTP %s)", err.code)
        return None, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as err:
        logger.warning("Device address lookup failed: %s", err)
        return None, None

    parts = [data.get(k) for k in ("addressLine1", "addressLine2", "addressLine3",
                                   "city", "stateOrRegion", "postalCode")]
    address = ", ".join(p.strip() for p in parts if p and p.strip())
    return (address or None), data.get("countryCode")


def permission_needed():
    response = speech_response(
        "I need your address to work out travel times from here. I've sent a card to "
        "the Alexa app so you can allow address access. You can also add HOME_ADDRESS to the skill's settings.",
        end_session=True,
    )
    response["card"] = {"type": "AskForPermissionsConsent", "permissions": [ADDRESS_PERMISSION]}
    return build_response(response)


def speech_response(text, end_session, reprompt=None):
    response = {
        "outputSpeech": {"type": "PlainText", "text": text},
        "card": {"type": "Simple", "title": CARD_TITLE, "content": text},
        "shouldEndSession": end_session,
    }
    if reprompt:
        response["reprompt"] = {"outputSpeech": {"type": "PlainText", "text": reprompt}}
    return response


def tell(text):
    return build_response(speech_response(text, end_session=True))


def ask(text, reprompt):
    return build_response(speech_response(text, end_session=False, reprompt=reprompt))


def build_response(response):
    return {"version": "1.0", "sessionAttributes": {}, "response": response}
