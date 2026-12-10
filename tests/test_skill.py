import io
import json
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

import google_routes  # noqa: E402
import lambda_function as skill  # noqa: E402


# ---------- helpers ----------

class FakeResponse:
    def __init__(self, body, status=200):
        self._body = json.dumps(body).encode() if body is not None else b""
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, message):
    body = io.BytesIO(json.dumps({"error": {"message": message}}).encode())
    return urllib.error.HTTPError("https://x", code, "err", {}, body)


ROUTE_JSON = {
    "routes": [{
        "duration": "2700s",
        "staticDuration": "2280s",
        "distanceMeters": 40234,
        "description": "M6",
    }]
}


def intent_event(name, slots=None, with_device=True):
    event = {
        "session": {"application": {"applicationId": "amzn1.ask.skill.test"}},
        "context": {"System": {"application": {"applicationId": "amzn1.ask.skill.test"}}},
        "request": {"type": "IntentRequest", "intent": {
            "name": name,
            "slots": {k: {"name": k, "value": v} for k, v in (slots or {}).items()},
        }},
    }
    if with_device:
        event["context"]["System"].update({
            "apiAccessToken": "token",
            "apiEndpoint": "https://api.amazonalexa.com",
            "device": {"deviceId": "device-1"},
        })
    return event


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for key in ("WORK_ADDRESS", "HOME_ADDRESS", "REGION_CODE", "TRAVEL_MODE", "UNITS",
                "SKILL_ID", "LANGUAGE_CODE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-key")
    monkeypatch.setattr(skill, "SETTINGS_PATH", "/nonexistent/settings.json")
    skill._settings_cache.clear()


@pytest.fixture
def http(monkeypatch):
    """Route urlopen calls to fakes; records requests."""
    calls = []
    state = {"routes": lambda req: FakeResponse(ROUTE_JSON),
             "address": lambda req: FakeResponse({
                 "addressLine1": "1 High Street", "city": "Leamington Spa",
                 "postalCode": "CV32 4AA", "countryCode": "GB"})}

    def fake_urlopen(req, timeout=None):
        calls.append(req)
        handler = state["routes"] if "routes.googleapis.com" in req.full_url else state["address"]
        result = handler(req)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(skill.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(google_routes.urllib.request, "urlopen", fake_urlopen)
    state["calls"] = calls
    return state


def speech(resp):
    return resp["response"]["outputSpeech"]["text"]


def routes_body(http):
    req = [c for c in http["calls"] if "routes.googleapis.com" in c.full_url][-1]
    return json.loads(req.data), req


# ---------- Routes client ----------

def test_request_body_uses_traffic_for_driving():
    body = google_routes.build_request("A", "B", "drive", "GB", None)
    assert body == {"origin": {"address": "A"}, "destination": {"address": "B"},
                    "travelMode": "DRIVE", "routingPreference": "TRAFFIC_AWARE", "regionCode": "gb"}


def test_request_body_omits_traffic_for_walking():
    body = google_routes.build_request("A", "B", "WALK")
    assert "routingPreference" not in body


def test_invalid_travel_mode_rejected():
    with pytest.raises(ValueError):
        google_routes.build_request("A", "B", "TELEPORT")


def test_compute_route_sends_key_and_field_mask(http):
    route = google_routes.compute_route("k", "A", "B")
    _, req = routes_body(http)
    assert req.get_header("X-goog-api-key") == "k"
    assert "routes.duration" in req.get_header("X-goog-fieldmask")
    assert route.duration_s == 2700 and route.traffic_delay_s == 420 and route.description == "M6"


def test_empty_routes_is_place_not_found(http):
    http["routes"] = lambda req: FakeResponse({})
    with pytest.raises(google_routes.PlaceNotFound):
        google_routes.compute_route("k", "A", "Nowhere")


def test_403_is_auth_error(http):
    http["routes"] = lambda req: http_error(403, "Routes API has not been used in project")
    with pytest.raises(google_routes.AuthError):
        google_routes.compute_route("k", "A", "B")


def test_missing_key_is_auth_error():
    with pytest.raises(google_routes.AuthError):
        google_routes.compute_route("", "A", "B")


# ---------- speech formatting ----------

@pytest.mark.parametrize("seconds,text", [
    (20, "1 minute"), (60, "1 minute"), (1500, "25 minutes"),
    (3600, "1 hour"), (3720, "1 hour and 2 minutes"), (7500, "2 hours and 5 minutes"),
])
def test_spoken_duration(seconds, text):
    assert skill.spoken_duration(seconds) == text


@pytest.mark.parametrize("meters,units,text", [
    (1609, "IMPERIAL", "1 mile"), (4000, "IMPERIAL", "2.5 miles"), (40234, "IMPERIAL", "25 miles"),
    (4000, "METRIC", "4 kilometres"), (42000, "METRIC", "42 kilometres"),
])
def test_spoken_distance(meters, units, text):
    assert skill.spoken_distance(meters, units) == text


def test_units_default_by_region(monkeypatch):
    assert skill.units_for("GB") == "IMPERIAL"
    assert skill.units_for("DE") == "METRIC"
    monkeypatch.setenv("UNITS", "metric")
    assert skill.units_for("US") == "METRIC"


# ---------- intents ----------

def test_launch_keeps_session_open():
    resp = skill.lambda_handler({"request": {"type": "LaunchRequest"}}, None)
    assert resp["response"]["shouldEndSession"] is False
    assert resp["response"]["reprompt"]["outputSpeech"]["text"]


def test_directions_to_uses_device_address(http):
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Coventry"}), None)
    body, _ = routes_body(http)
    assert body["origin"]["address"] == "1 High Street, Leamington Spa, CV32 4AA"
    assert body["destination"]["address"] == "Coventry"
    assert body["regionCode"] == "gb"
    assert speech(resp) == ("Right now, it takes 45 minutes to get to Coventry, via M6. "
                            "It's 25 miles. Traffic is adding about 7 minutes.")
    assert resp["response"]["shouldEndSession"] is True


def test_directions_to_falls_back_to_home_address(http, monkeypatch):
    http["address"] = lambda req: http_error(403, "forbidden")
    monkeypatch.setenv("HOME_ADDRESS", "10 Downing Street, London")
    skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Coventry"}), None)
    body, _ = routes_body(http)
    assert body["origin"]["address"] == "10 Downing Street, London"


def test_directions_to_asks_for_permission_without_any_address(http):
    http["address"] = lambda req: http_error(403, "forbidden")
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Coventry"}), None)
    assert resp["response"]["card"] == {"type": "AskForPermissionsConsent",
                                        "permissions": ["read::alexa:device:all:address"]}


def test_directions_from_to_does_not_need_device(http):
    resp = skill.lambda_handler(intent_event("GetDirectionsFromTo",
                                             {"origin": "London", "destination": "Glasgow"},
                                             with_device=False), None)
    assert "from London to Glasgow" in speech(resp)


def test_missing_destination_reprompts():
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {}), None)
    assert resp["response"]["shouldEndSession"] is False


def test_unknown_place_asks_again(http):
    http["routes"] = lambda req: FakeResponse({})
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Zzyzx"}), None)
    assert "couldn't find" in speech(resp)
    assert resp["response"]["shouldEndSession"] is False
    assert resp["response"]["reprompt"]["outputSpeech"]["text"]


def test_bad_key_is_explained(http):
    http["routes"] = lambda req: http_error(403, "API key not valid")
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Coventry"}), None)
    assert "API key" in speech(resp)


def test_commute_to_and_from_work(http, monkeypatch):
    monkeypatch.setenv("WORK_ADDRESS", "Warwick University")
    resp = skill.lambda_handler(intent_event("GetCommuteToWork"), None)
    body, _ = routes_body(http)
    assert body["destination"]["address"] == "Warwick University"
    assert "from home to work" in speech(resp)

    resp = skill.lambda_handler(intent_event("GetCommuteFromWork"), None)
    body, _ = routes_body(http)
    assert body["origin"]["address"] == "Warwick University"
    assert "from work to home" in speech(resp)


def test_commute_without_work_address():
    resp = skill.lambda_handler(intent_event("GetCommuteToWork"), None)
    assert "WORK_ADDRESS" in speech(resp)


def test_walking_mode_skips_traffic_sentence(http, monkeypatch):
    monkeypatch.setenv("TRAVEL_MODE", "WALK")
    resp = skill.lambda_handler(intent_event("GetDirectionsFromTo",
                                             {"origin": "A", "destination": "B"}), None)
    assert "Traffic" not in speech(resp)
    assert "routingPreference" not in routes_body(http)[0]


def test_skill_id_mismatch_rejected(monkeypatch):
    monkeypatch.setenv("SKILL_ID", "amzn1.ask.skill.other")
    with pytest.raises(skill.SkillIdMismatch):
        skill.lambda_handler(intent_event("AMAZON.HelpIntent"), None)


def test_stop_and_session_end():
    assert skill.lambda_handler(intent_event("AMAZON.StopIntent"), None)["response"]["shouldEndSession"]
    assert skill.lambda_handler({"request": {"type": "SessionEndedRequest"}}, None)["response"] == {}


def test_access_token_is_never_logged(http, caplog):
    caplog.set_level("DEBUG")
    http["address"] = lambda req: http_error(403, "forbidden")
    skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "X"}), None)
    assert "token" not in caplog.text.lower()


def test_invalid_key_400_is_auth_error(http):
    # Real response from routes.googleapis.com for a bad key (HTTP 400, not 403).
    body = {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                      "status": "INVALID_ARGUMENT",
                      "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo",
                                   "reason": "API_KEY_INVALID"}]}}
    http["routes"] = lambda req: urllib.error.HTTPError(
        "https://x", 400, "err", {}, io.BytesIO(json.dumps(body).encode()))
    with pytest.raises(google_routes.AuthError):
        google_routes.compute_route("bad", "A", "B")


def test_429_is_quota_exceeded(http):
    http["routes"] = lambda req: http_error(429, "Quota exceeded for quota metric 'Compute Routes requests'")
    with pytest.raises(google_routes.QuotaExceeded):
        google_routes.compute_route("k", "A", "B")


def test_daily_limit_is_explained(http):
    http["routes"] = lambda req: http_error(429, "Quota exceeded")
    resp = skill.lambda_handler(intent_event("GetDirectionsTo", {"destination": "Coventry"}), None)
    assert "daily limit" in speech(resp)
    assert resp["response"]["shouldEndSession"] is True


# ---------- settings.json (for Alexa-hosted skills) ----------

@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(skill, "SETTINGS_PATH", str(path))
    skill._settings_cache.clear()
    yield path
    skill._settings_cache.clear()


def test_settings_file_supplies_key_and_addresses(http, settings_file, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY")
    settings_file.write_text(json.dumps({"GOOGLE_MAPS_API_KEY": "file-key",
                                         "WORK_ADDRESS": "Warwick University"}))
    resp = skill.lambda_handler(intent_event("GetCommuteToWork"), None)
    body, req = routes_body(http)
    assert req.get_header("X-goog-api-key") == "file-key"
    assert body["destination"]["address"] == "Warwick University"
    assert "from home to work" in speech(resp)


def test_environment_overrides_settings_file(settings_file):
    settings_file.write_text(json.dumps({"GOOGLE_MAPS_API_KEY": "file-key"}))
    assert skill.get_setting("GOOGLE_MAPS_API_KEY") == "test-key"


def test_blank_settings_are_ignored(settings_file, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY")
    settings_file.write_text(json.dumps({"GOOGLE_MAPS_API_KEY": "", "HOME_ADDRESS": "  "}))
    assert skill.get_setting("GOOGLE_MAPS_API_KEY") is None
    assert skill.get_setting("HOME_ADDRESS") is None


def test_missing_or_broken_settings_file_is_ignored(settings_file, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY")
    assert skill.get_setting("GOOGLE_MAPS_API_KEY") is None
    skill._settings_cache.clear()
    settings_file.write_text("{not json")
    assert skill.get_setting("GOOGLE_MAPS_API_KEY") is None
