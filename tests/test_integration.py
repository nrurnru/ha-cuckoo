import json
import ssl
from datetime import timedelta
from email.utils import format_datetime
from pathlib import Path
from time import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.cuckoo_iot.api import BASE_URL, Cooldown
from custom_components.cuckoo_iot.const import (
    COGNITO_URL,
    DOMAIN,
    INTERVAL,
    MQTT_TOPIC,
    PUSH_INTERVAL,
    REFRESH_TOKEN,
)
from custom_components.cuckoo_iot.coordinator import minutes, parse_status
from custom_components.cuckoo_iot.push import Push

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
STATUS = BASE_URL + "/devices/demo/statuses"


@pytest.fixture(autouse=True)
def mqtt_client():
    """Keep the integration off the real broker and expose the paho mock."""
    with patch("custom_components.cuckoo_iot.push.mqtt.Client") as client:
        client.return_value = MagicMock()
        yield client.return_value


def fixture(name):
    return json.loads((Path(__file__).parent / "fixtures" / f"{name}.json").read_text())


def discovery(mock):
    mock.get(BASE_URL + "/user-place/me", json={"list": [{"placeId": "home"}]})
    path = BASE_URL + "/devices/user/device/place/home"
    cooker = {
        "deviceId": "demo",
        "deviceType": "RICE_COOKER",
        "deviceNickname": "Kitchen",
        "modelCode": "CRP-NHTRNL0610TFGW",
    }
    mock.get(path, json={"list": [cooker, cooker, {"deviceType": "OTHER"}]})
    mock.get(path + "/demo", json=cooker)
    mock.get(STATUS, json=fixture("cooking"))


def login(mock, key=10):
    token = uuid4().hex
    mock.post(
        BASE_URL + "/login",
        json={"accessToken": token, "refreshToken": uuid4().hex, "expiresIn": 86400},
    )
    mock.get(BASE_URL + "/me", json={"userKey": key})
    return token


def entry_for(hass, lifetime=3600):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="10",
        data={"access_token": uuid4().hex, "expires_at": time() + lifetime},
    )
    entry.add_to_hass(hass)
    return entry


async def sign_in(hass, flow=None):
    if flow is None:
        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"username": "tester", "password": uuid4().hex}
    )


async def test_login_reload_and_duplicates(hass, aioclient_mock):
    mock = aioclient_mock
    token = login(mock)
    discovery(mock)
    result = await sign_in(hass)
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state == ConfigEntryState.LOADED
    assert set(entry.data) == {"access_token", "expires_at", "refresh_token"}
    assert entry.data["access_token"] == token
    assert entry.data["expires_at"] == pytest.approx(time() + 86400, abs=3, rel=0)
    assert mock.mock_calls[0][0] == "POST"
    assert set(mock.mock_calls[0][2]) == {"username", "password"}
    assert all(
        method == "GET" and headers["Authorization"] == "Bearer " + token
        for method, _, _, headers in mock.mock_calls[1:]
    )
    assert mock.call_count == 6
    mock.clear_requests()
    discovery(mock)
    await hass.config_entries.async_reload(entry.entry_id)
    assert mock.call_count == 4
    assert all(method == "GET" for method, *_ in mock.mock_calls)
    token = login(mock)
    assert (await sign_in(hass))["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert entry.data["access_token"] == token
    assert (
        len(er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)) == 6
    )


@pytest.mark.parametrize(
    ("code", "error"), [(401, "invalid_auth"), (500, "cannot_connect")]
)
async def test_login_error(hass, aioclient_mock, code, error):
    aioclient_mock.post(BASE_URL + "/login", status=code)
    assert (await sign_in(hass))["errors"] == {"base": error}


async def test_expiry_reauth(hass, aioclient_mock):
    entry = entry_for(hass, -1)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 0
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["step_id"] == "reauth_confirm"
    login(aioclient_mock, 20)
    assert (await sign_in(hass, flow))["reason"] == "wrong_account"
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    aioclient_mock.clear_requests()
    token = login(aioclient_mock)
    discovery(aioclient_mock)
    assert (await sign_in(hass, flow))["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data["access_token"] == token
    assert entry.state == ConfigEntryState.LOADED


async def test_polling(hass, aioclient_mock):
    mock = aioclient_mock
    discovery(mock)
    entry = entry_for(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (coordinator,) = entry.runtime_data
    assert coordinator.update_interval.total_seconds() == 60
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)

    def states():
        return {
            e.unique_id.removeprefix("demo_"): hass.states.get(e.entity_id).state
            for e in entities
        }

    assert states() == dict(
        mode="cooking",
        menu="rice_00006",
        remaining_time="2",
        keep_warm_time="0",
        lid="off",
        online="on",
    )

    async def refresh(**kwargs):
        mock.clear_requests()
        mock.get(STATUS, **kwargs)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        assert mock.call_count == 1

    warm = fixture("warm")
    await refresh(json=warm)
    assert states() == dict(
        mode="keeping_warm",
        menu="none",
        remaining_time="0",
        keep_warm_time="0",
        lid="on",
        online="on",
    )
    warm["deviceControl"]["deviceStatus"] = "offline"
    await refresh(json=warm)
    assert states()["online"] == "off"
    assert list(states().values()).count("unavailable") == 5
    await refresh(exc=TimeoutError())
    assert set(states().values()) == {"unavailable"}
    await refresh(json={})
    assert set(states().values()) == {"unknown"}
    await refresh(json=fixture("cooking"))
    assert states()["mode"] == "cooking"
    idle = fixture("cooking")
    idle["operation"].update(
        mode="none", riceMenu="none", menuRemainingTime={"hour": "0", "minute": "29"}
    )
    await refresh(json=idle)
    assert states()["mode"] == "none"
    assert states()["remaining_time"] == "0"
    idle["operation"]["riceMenu"] = "rice_99999"
    await refresh(json=idle)
    assert states()["menu"] == "unknown"
    idle["operation"]["mode"] = "unrecognized"
    await refresh(json=idle)
    assert states()["mode"] == "unknown"
    await refresh(status=401)
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_backoff(hass, aioclient_mock):
    entry = entry_for(hass)
    discovery(aioclient_mock)
    await hass.config_entries.async_setup(entry.entry_id)
    (coordinator,) = entry.runtime_data
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATUS, status=429, headers={"Retry-After": "120"})
    await coordinator.async_refresh()
    await coordinator.async_refresh()
    assert aioclient_mock.call_count == 1
    assert 115 < coordinator.client.cooldown.remaining <= 120


def test_values():
    assert minutes({"hour": "2", "minute": "03"}) == 123
    assert minutes({"hour": "0", "minute": "60"}) is None
    assert all(
        v is None
        for v in parse_status(
            {"operation": {"mode": [], "riceMenu": False}, "sensorValue": 1}
        ).values()
    )


async def test_scheduled_refresh(hass, aioclient_mock):
    discovery(aioclient_mock)
    entry = entry_for(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATUS, json=fixture("warm"))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1
    assert entry.runtime_data[0].data["mode"] == "keeping_warm"


def test_localization():
    root = Path(__file__).parents[1] / "custom_components" / DOMAIN

    def keys(data):
        return (
            {key: keys(value) for key, value in data.items()}
            if isinstance(data, dict)
            else None
        )

    source = json.loads((root / "strings.json").read_text())
    assert source == json.loads((root / "translations/en.json").read_text())
    assert keys(source) == keys(json.loads((root / "translations/ko.json").read_text()))


def test_retry_after():
    cooldown = Cooldown()
    deadline = dt_util.utcnow().replace(tzinfo=None) + timedelta(seconds=600)
    cooldown.defer(format_datetime(deadline))  # naive dates are sent as "-0000"
    assert 595 < cooldown.remaining <= 600
    cooldown = Cooldown()
    cooldown.defer("99999999")
    assert 3595 < cooldown.remaining <= 3600
    cooldown = Cooldown()
    cooldown.defer("invalid")
    assert 55 < cooldown.remaining <= 60


async def test_push(hass, aioclient_mock, mqtt_client):
    discovery(aioclient_mock)
    entry = entry_for(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    (coordinator,) = entry.runtime_data
    # Setup opens the shared connection in paho's own thread.
    assert mqtt_client.connect_async.called
    assert mqtt_client.loop_start.called
    assert mqtt_client.tls_set_context.called
    assert coordinator.update_interval == INTERVAL

    push = Push(hass, entry.runtime_data, ssl.create_default_context())
    topic = MQTT_TOPIC.format(device="demo")

    push._on_connect(push._client, None, None, 0)
    await hass.async_block_till_done()
    push._client.subscribe.assert_called_once_with(topic, qos=0)
    assert coordinator.update_interval == PUSH_INTERVAL

    message = SimpleNamespace(topic=topic, payload=json.dumps(fixture("warm")).encode())
    push._on_message(push._client, None, message)
    await hass.async_block_till_done()
    assert coordinator.data["mode"] == "keeping_warm"
    assert hass.states.get("sensor.kitchen_operating_mode").state == "keeping_warm"

    # Unknown topics and bad payloads are ignored, not crashed on.
    push._on_message(
        push._client, None, SimpleNamespace(topic="things.x.reported", payload=b"{}")
    )
    push._on_message(
        push._client, None, SimpleNamespace(topic=topic, payload=b"not json")
    )
    await hass.async_block_till_done()
    assert coordinator.data["mode"] == "keeping_warm"

    push._on_disconnect(push._client, None, None, 0)
    await hass.async_block_till_done()
    assert coordinator.update_interval == INTERVAL

    # A refused connection neither subscribes nor slows polling.
    push._client.subscribe.reset_mock()
    push._on_connect(push._client, None, None, 5)
    await hass.async_block_till_done()
    push._client.subscribe.assert_not_called()
    assert coordinator.update_interval == INTERVAL

    # Unloading the entry closes the shared connection.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert mqtt_client.disconnect.called
    assert mqtt_client.loop_stop.called


def refresh_entry(hass, lifetime):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="10",
        data={
            "access_token": uuid4().hex,
            "expires_at": time() + lifetime,
            REFRESH_TOKEN: uuid4().hex,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_token_refresh(hass, aioclient_mock):
    # A token near expiry is renewed against Cognito before the first request.
    token = uuid4().hex
    aioclient_mock.post(
        COGNITO_URL,
        json={"AuthenticationResult": {"AccessToken": token, "ExpiresIn": 86400}},
    )
    discovery(aioclient_mock)
    entry = refresh_entry(hass, 30)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state == ConfigEntryState.LOADED
    assert (
        aioclient_mock.mock_calls[0][1].host
        == "cognito-idp.ap-northeast-2.amazonaws.com"
    )
    assert entry.data["access_token"] == token
    assert entry.data["expires_at"] == pytest.approx(time() + 86400, abs=3, rel=0)
    assert all(
        headers["Authorization"] == "Bearer " + token
        for method, _, _, headers in aioclient_mock.mock_calls
        if method == "GET"
    )


async def test_refresh_rejected_triggers_reauth(hass, aioclient_mock):
    aioclient_mock.post(
        COGNITO_URL, status=400, json={"__type": "NotAuthorizedException"}
    )
    entry = refresh_entry(hass, -10)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state == ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["step_id"] == "reauth_confirm"


async def test_refresh_throttled_retries(hass, aioclient_mock):
    # A 400 that is not a dead token (e.g. throttling) retries, never reauth.
    aioclient_mock.post(
        COGNITO_URL, status=400, json={"__type": "TooManyRequestsException"}
    )
    entry = refresh_entry(hass, -10)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state == ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)


async def test_refresh_failure_keeps_valid_token(hass, aioclient_mock):
    # A refresh outage inside the renewal margin must not drop a token that is
    # still valid; keep polling with it.
    aioclient_mock.post(COGNITO_URL, status=500)
    discovery(aioclient_mock)
    token = uuid4().hex
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="10",
        data={
            "access_token": token,
            "expires_at": time() + 90,
            REFRESH_TOKEN: uuid4().hex,
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state == ConfigEntryState.LOADED
    assert entry.data["access_token"] == token
    assert any(
        headers["Authorization"] == "Bearer " + token
        for method, _, _, headers in aioclient_mock.mock_calls
        if method == "GET"
    )
