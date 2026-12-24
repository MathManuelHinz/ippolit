# Zigbee: Mosquitto and Zigbee2MQTT

These are the two podman containers that bring the Zigbee door sensors to ippolit. Both use the
host network, like ippolit, and are started by systemd user units at login.

| Part | Container | Unit | Listens on | Settings and data |
|---|---|---|---|---|
| MQTT broker | `mosquitto` | `mosquitto.service` | 127.0.0.1:1883 (only this PC, no password) | `~/.config/mosquitto/mosquitto.conf`, `~/.local/share/mosquitto/` |
| Zigbee2MQTT | `zigbee2mqtt` | `zigbee2mqtt.service` | web page on http://localhost:8081 (only this PC) | `~/.config/zigbee2mqtt/` |

The coordinator is the **SONOFF Dongle Plus MG24**: EFR32MG24 with EmberZNet 7.4.5 as shipped,
`adapter: ember`, 115200 baud. The container reaches it by its serial number under
`/dev/serial/by-id/`, so any USB port works. Rootless podman needs `group_add: keep-groups` for
this, because the port belongs to the group `uucp`. The network runs on channel 25, between the
usual Wi-Fi channels.

**`~/.config/zigbee2mqtt/configuration.yaml` holds the network key** (generated on the first
start, 2026-12-23), next to `coordinator_backup.json` and `database.db` (the paired devices).
Keep the folder private and keep a copy of it. Without it every sensor has to be paired again.

## Devices

| Name in Zigbee2MQTT | Model | Where |
|---|---|---|
| Loggia door | SNZB-04P | loggia door (main source of fresh air; tilted counts as open) |
| Front door | SNZB-04P | front door (paired 2026-12-23) |

## Everyday use

- **Pair a sensor:** on http://localhost:8081 click "Permit join (All)", or run
  `python -m ippolit.collectors.zigbee pair` in the ippolit repo. Then hold the sensor's button
  for 5 s until its light blinks. Rename it on the device page; ippolit keeps the history.
- **Mounting an SNZB-04P:** the magnet must sit within about 1-1.5 cm of the sensor, lined up with
  the mark on its side. Otherwise "closed" flickers to "open".
- **Logs:** `journalctl --user -u zigbee2mqtt -f`
- **Raw messages:** `podman exec mosquitto mosquitto_sub -t 'zigbee2mqtt/#' -v`
- **Update Zigbee2MQTT:**
  `podman pull docker.io/koenkk/zigbee2mqtt:latest`, then
  `systemctl --user stop zigbee2mqtt && podman rm zigbee2mqtt && podman-compose up --no-start zigbee2mqtt && systemctl --user start zigbee2mqtt`

## Recreate the containers

```sh
cd ~/Documents/repos/ippolit/zigbee
systemctl --user stop zigbee2mqtt mosquitto
podman-compose down && podman-compose up --no-start
systemctl --user start mosquitto zigbee2mqtt
```
