"""
Door sensors over Zigbee (e.g. SONOFF SNZB-04P), read from Zigbee2MQTT.

Zigbee2MQTT (its own podman container, see zigbee/README.md) talks to the sensors through
the USB dongle and publishes every message of a device to the MQTT broker on this PC, as
JSON on the topic zigbee2mqtt/<friendly name>. A contact sensor reports "contact": true
while the magnet is near it (door closed) and false when the door is open.

While the API runs, a thread follows the broker and records in the door database
(settings.zigbee.url) every opening and closing, and each sensor's battery and signal.
Zigbee2MQTT is set to keep ("retain") the last message of each device in the broker, so
after a restart ippolit learns the current state of every door at once; a change it only
learns that way is marked late (the time is when the sensor last spoke).

Only reading, with one exception the user starts by hand: `pair` asks Zigbee2MQTT to let new
devices join for a few minutes.

Follow the messages in the foreground:   python -m ippolit.collectors.zigbee watch
Let a new sensor join (about 4 min):    python -m ippolit.collectors.zigbee pair
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import paho.mqtt.client as mqtt

from ..config import settings
from ..database import doors_db_manager
from ..models import DoorEvent, DoorSensor

log = logging.getLogger("ippolit.zigbee")

# Topics below the base topic that are not a device's state
NOT_STATE = ("/set", "/get", "/availability")
# Messages of devices not yet in Zigbee2MQTT's device list, kept until the list arrives
MAX_PENDING = 50

# What the API shows about the link (filled by the thread)
link_state: Dict[str, Any] = {
    "configured": settings.zigbee.enabled,
    "connected": False,      # to the broker
    "bridge": None,          # Zigbee2MQTT: "online" or "offline"
    "permit_join": False,    # new devices may join right now
    "permit_join_end": None,  # until when (UTC)
}

_lock = threading.Lock()
_devices: Dict[str, Dict[str, Optional[str]]] = {}  # friendly name -> ieee, model
_pending: Dict[str, Tuple[Dict[str, Any], bool, datetime]] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def parse_time(value: Any) -> Optional[datetime]:
    """Zigbee2MQTT's last_seen (ISO 8601 with offset) as naive UTC; None if missing or odd."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()  # local time without offset
    return moment.astimezone(timezone.utc).replace(tzinfo=None)


def _int(value: Any) -> Optional[int]:
    return int(round(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def process(ieee: str, name: str, model: Optional[str], payload: Dict[str, Any],
            now: datetime, retained: bool = False) -> Optional[str]:
    """Record one message of a device. Returns "opened" or "closed" if the door changed.

    Only devices that report "contact" are recorded; for others nothing is written."""
    contact = payload.get("contact")
    if not isinstance(contact, bool):
        contact = None
    seen = min(parse_time(payload.get("last_seen")) or now, now)
    with doors_db_manager.session_factory() as db:
        sensor = db.query(DoorSensor).filter(DoorSensor.ieee == ieee).one_or_none()
        if sensor is None:
            if contact is None:
                return None  # not a contact sensor (or nothing to say yet)
            sensor = DoorSensor(ieee=ieee, name=name)
            db.add(sensor)
            db.flush()
        sensor.name = name
        sensor.model = model or sensor.model
        for field in ("battery", "voltage", "linkquality"):
            if _int(payload.get(field)) is not None:
                setattr(sensor, field, _int(payload[field]))
        if isinstance(payload.get("tamper"), bool):
            sensor.tamper = payload["tamper"]
        sensor.last_seen_at = max(seen, sensor.last_seen_at or seen)
        sensor.last_report = json.dumps(payload, ensure_ascii=False)
        result = None
        stale = retained and sensor.changed_at is not None and seen < sensor.changed_at
        if contact is not None and not stale and sensor.is_open is not (not contact):
            is_open = not contact
            db.add(DoorEvent(sensor_id=sensor.id, at=seen, is_open=is_open, late=retained,
                             battery=sensor.battery))
            sensor.is_open = is_open
            sensor.changed_at = seen
            result = "opened" if is_open else "closed"
        db.commit()
    if result:
        log.info("Door: %s %s%s", name, result, " (seen late)" if retained else "")
    return result


def set_devices(devices: List[Dict[str, Any]], now: datetime) -> None:
    """Zigbee2MQTT's device list: which friendly name is which device. Messages that waited
    for it are recorded now."""
    with _lock:
        _devices.clear()
        for device in devices:
            if device.get("type") == "Coordinator" or not device.get("friendly_name"):
                continue
            _devices[device["friendly_name"]] = {
                "ieee": device.get("ieee_address"),
                "model": (device.get("definition") or {}).get("model"),
            }
        waiting = {name: _pending.pop(name) for name in list(_pending) if name in _devices}
    for name, (payload, retained, received) in waiting.items():
        handle_state(name, payload, retained, received)


def handle_state(name: str, payload: Dict[str, Any], retained: bool, now: datetime) -> Optional[str]:
    with _lock:
        device = _devices.get(name)
        if device is None or not device.get("ieee"):
            if len(_pending) < MAX_PENDING or name in _pending:
                _pending[name] = (payload, retained, now)
            return None
    return process(device["ieee"], name, device.get("model"), payload, now, retained)


def handle_message(topic: str, raw: bytes, retained: bool, now: Optional[datetime] = None) -> None:
    """One MQTT message below the base topic."""
    now = now or _now()
    base = settings.zigbee.base_topic.rstrip("/") + "/"
    if not topic.startswith(base):
        return
    rest = topic[len(base):]
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = raw.decode("utf-8", "replace") if raw else None
    if rest == "bridge/state":
        link_state["bridge"] = payload.get("state") if isinstance(payload, dict) else payload
    elif rest == "bridge/info" and isinstance(payload, dict):
        link_state["permit_join"] = bool(payload.get("permit_join"))
        end = payload.get("permit_join_end")
        link_state["permit_join_end"] = (datetime.fromtimestamp(end / 1000, timezone.utc).replace(tzinfo=None)
                                         if link_state["permit_join"] and isinstance(end, (int, float)) else None)
    elif rest == "bridge/devices" and isinstance(payload, list):
        set_devices(payload, now)
    elif rest.startswith("bridge/") or rest.endswith(NOT_STATE) or not isinstance(payload, dict):
        return
    else:
        handle_state(rest, payload, retained, now)


def _on_connect(client, userdata, flags, reason_code, properties=None):
    if reason_code.is_failure:
        log.warning("Doors: broker refused the connection (%s)", reason_code)
        return
    link_state["connected"] = True
    client.subscribe(settings.zigbee.base_topic.rstrip("/") + "/#")
    log.info("Doors: connected to the MQTT broker")


def _on_disconnect(client, userdata, flags, reason_code, properties=None):
    if link_state["connected"]:
        log.warning("Doors: lost the MQTT broker (%s)", reason_code)
    link_state["connected"] = False


def _on_message(client, userdata, message):
    try:
        handle_message(message.topic, message.payload, bool(message.retain))
    except Exception:
        log.exception("Doors: could not record a message on %s", message.topic)


def _client(client_id: str) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=60)
    return client


def run_forever() -> None:
    """Follow the broker while the API runs; paho reconnects by itself."""
    if not settings.zigbee.enabled:
        return
    doors_db_manager.create_tables()
    doors_db_manager.add_missing_columns()
    while True:
        try:
            client = _client("ippolit-doors")
            client.on_connect = _on_connect
            client.on_disconnect = _on_disconnect
            client.on_message = _on_message
            client.connect_async(settings.zigbee.mqtt_host, settings.zigbee.mqtt_port, keepalive=60)
            client.loop_forever(retry_first_connection=True)
        except Exception:
            log.exception("Doors: MQTT loop stopped")
        link_state["connected"] = False
        time.sleep(30)


def _watch() -> None:
    def show(client, userdata, message):
        retained = " (kept)" if message.retain else ""
        print(f"{datetime.now():%H:%M:%S} {message.topic}{retained}: {message.payload.decode('utf-8', 'replace')[:500]}")

    client = _client("ippolit-doors-watch")
    client.on_connect = lambda c, *a: c.subscribe(settings.zigbee.base_topic.rstrip("/") + "/#")
    client.on_message = show
    client.connect(settings.zigbee.mqtt_host, settings.zigbee.mqtt_port)
    client.loop_forever()


def _pair(seconds: int) -> None:
    client = _client("ippolit-doors-pair")
    client.connect(settings.zigbee.mqtt_host, settings.zigbee.mqtt_port)
    client.loop_start()
    info = client.publish(settings.zigbee.base_topic.rstrip("/") + "/bridge/request/permit_join",
                          json.dumps({"time": seconds}))
    info.wait_for_publish(5)
    client.loop_stop()
    client.disconnect()
    print(f"New devices may join for {seconds} s: hold the sensor's button for 5 s until its light blinks.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("watch", help="print every message of Zigbee2MQTT")
    pair = sub.add_parser("pair", help="let new devices join for a while")
    pair.add_argument("seconds", nargs="?", type=int, default=254, help="1-254, default 254")
    args = parser.parse_args()
    if args.command == "watch":
        _watch()
    else:
        _pair(max(1, min(254, args.seconds)))


if __name__ == "__main__":
    main()
