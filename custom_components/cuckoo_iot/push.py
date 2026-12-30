"""Receive cooker status over the Cuckoo MQTT broker.

One connection per config entry subscribes to every cooker's reported topic.
Status messages arrive only when something changes or in reply to a report
request, so REST polling stays on as a slower fallback while connected and
runs at full speed whenever the connection is down.
"""

import json
import logging
import ssl
import uuid

import paho.mqtt.client as mqtt
from homeassistant.core import HomeAssistant, callback

from .const import (
    MQTT_HOST,
    MQTT_PASSWORD,
    MQTT_PORT,
    MQTT_TOPIC,
    MQTT_USERNAME,
)
from .coordinator import Coordinator

_LOGGER = logging.getLogger(__name__)


class Push:
    """Manage the shared MQTT connection and route messages to coordinators."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinators: list[Coordinator],
        ssl_context: ssl.SSLContext,
    ):
        self.hass = hass
        self._by_topic = {
            MQTT_TOPIC.format(device=c.cooker.id): c for c in coordinators
        }
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"cuckoo_iot_{uuid.uuid4().hex}",
        )
        self._client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)
        self._client.tls_set_context(ssl_context)
        self._client.reconnect_delay_set(min_delay=1, max_delay=300)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self) -> None:
        """Open the connection in paho's background thread."""
        self._client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
        self._client.loop_start()

    def stop(self) -> None:
        """Close the connection and stop the background thread."""
        self._client.disconnect()
        self._client.loop_stop()

    # paho callbacks run in its own thread; hand work back to the event loop.

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code != 0:
            _LOGGER.warning("Cuckoo MQTT connect refused: %s", reason_code)
            return
        for topic in self._by_topic:
            client.subscribe(topic, qos=0)
        self.hass.loop.call_soon_threadsafe(self._set_connected, True)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self.hass.loop.call_soon_threadsafe(self._set_connected, False)

    def _on_message(self, client, userdata, message):
        coordinator = self._by_topic.get(message.topic)
        if coordinator is None:
            return
        try:
            raw = json.loads(message.payload)
        except (ValueError, TypeError):
            _LOGGER.debug("Ignoring unparseable MQTT payload on %s", message.topic)
            return
        if isinstance(raw, dict):
            self.hass.loop.call_soon_threadsafe(coordinator.handle_push, raw)

    @callback
    def _set_connected(self, connected: bool) -> None:
        for coordinator in self._by_topic.values():
            coordinator.set_push_connected(connected)
