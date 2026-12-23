"""The Miele washer and dryer over the local network, without Miele's cloud.

The appliances serve their own API on port 80 and announce it over mDNS as
`_mieleathome._tcp`. It needs no internet: when Miele's cloud is down (as on
2026-12-20, when its token endpoint answered 503 for a day) this still works.

Requests are signed `MieleH256`, HMAC-SHA256 over a canonical string, with a
64-byte GroupKey the household shares; answers come back AES-CBC encrypted.
Without a signature the appliance answers 404 to every path, to give nothing away.

Setup (once per appliance):
  1. Put the appliance into registration mode at its own panel
     (Settings -> Miele@home -> set up again / register).
  2. python -m ippolit.collectors.miele_local commission --host 192.168.1.167
     This generates a GroupID and GroupKey, saves them, and pushes them to the
     appliance. It REPLACES the keys the Miele app uses, so the app has to be
     paired again afterwards.
  3. python -m ippolit.collectors.miele_local devices --host 192.168.1.167

The protocol was worked out by the community, not documented by Miele: see
tiehfood/ha-miele-at-lan, akappner/MieleRESTServer and droman42/asyncmiele.
A firmware update can change it.
"""

from __future__ import annotations

import argparse
import binascii
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import secrets
import sys
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ..config import settings

log = logging.getLogger("ippolit.miele_local")

ACCEPT = "application/vnd.miele.v1+json"
USER_AGENT = "Miele@mobile 2.3.3 iOS"
# The spaces really are part of what the appliances are sent and sign.
CONTENT_TYPE = "application / vnd.miele.v1 + json; charset = utf - 8"
# Opens /Security/Commissioning/ and skips the cloud TAN check. Without it the
# appliance answers 404 there, as it does for every path it will not serve.
PAIRING_AUTH = "MielePairing:Pairing"
TIMEOUT = 15

GROUP_ID_BYTES = 8     # 16 hex characters
GROUP_KEY_BYTES = 64   # 128 hex characters


class MieleLocalError(Exception):
    """A local request to an appliance failed."""


# --- the keys ---------------------------------------------------------------------------------

def keys_file() -> Path:
    return Path(os.environ.get("IPPOLIT_MIELE_LOCAL_KEYS")
                or getattr(settings.miele, "local_keys_file", "")
                or Path.home() / ".config" / "ippolit" / "miele_local.json")


def generate_keys() -> Tuple[str, str]:
    """A fresh GroupID and GroupKey, as the Miele app makes them."""
    return (secrets.token_hex(GROUP_ID_BYTES).upper(),
            secrets.token_hex(GROUP_KEY_BYTES).upper())


def keys_valid(group_id: str, group_key: str) -> bool:
    """The appliance does not check what it is sent and can lock itself to a
    malformed key, so the shape is checked here before anything is sent."""
    def is_hex(value: str, length: int) -> bool:
        if len(value) != length:
            return False
        try:
            binascii.a2b_hex(value)
        except (binascii.Error, ValueError):
            return False
        return True
    return is_hex(group_id, GROUP_ID_BYTES * 2) and is_hex(group_key, GROUP_KEY_BYTES * 2)


def load_keys() -> Dict[str, Any]:
    path = keys_file()
    if not path.exists():
        raise MieleLocalError(
            f"no local Miele keys yet ({path}). Put the appliance into registration mode and run: "
            f"python -m ippolit.collectors.miele_local commission --host <ip>")
    return json.loads(path.read_text())


def save_keys(data: Dict[str, Any]) -> Path:
    path = keys_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    os.chmod(path, 0o600)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


def redact(value: str) -> str:
    return f"{value[:4]}...{value[-4:]} ({len(value)} characters)" if value else "(empty)"


# --- signing and encryption -------------------------------------------------------------------

def http_date() -> str:
    """Now, as the Date header that every signature covers (always in English:
    format_datetime does not follow the locale, strftime would)."""
    return format_datetime(dt.datetime.now(dt.timezone.utc), usegmt=True)


def sign(method: str, host: str, resource: str, date: str, group_id: bytes, group_key: bytes,
         content_type: str = "", body: bytes = b"") -> Tuple[str, bytes]:
    """The Authorization header of a request, and the IV for its body: the
    first 16 bytes of the signature."""
    canonical = (f"{method.upper()}\n{host}/{resource.lstrip('/')}\n"
                 f"{content_type}\n{ACCEPT}\n{date}\n").encode("utf-8") + body
    digest = hmac.new(group_key, canonical, hashlib.sha256).digest()
    return f"MieleH256 {group_id.hex().upper()}:{digest.hex().upper()}", digest[:16]


def decrypt(body: bytes, signature: bytes, group_key: bytes) -> bytes:
    """An answer is AES-CBC with the first half of the key and the first half
    of the signature as IV, padded with spaces."""
    key, iv = group_key[:len(group_key) // 2], signature[:len(signature) // 2]
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return (decryptor.update(body) + decryptor.finalize()).rstrip(b"\x20")


def _body_of(response: requests.Response, group_key: bytes) -> bytes:
    """The answer as sent, decrypted when it came signed."""
    header = response.headers.get("X-Signature")
    if not header:
        return response.content          # an error or text body, not encrypted
    sig_hex = header.split(":", 1)[-1]
    if len(sig_hex) % 2:
        sig_hex = "0" + sig_hex
    return decrypt(response.content, binascii.a2b_hex(sig_hex), group_key)


# --- talking to an appliance ------------------------------------------------------------------

def get(host: str, resource: str, group_id: Optional[str] = None,
        group_key: Optional[str] = None, timeout: float = TIMEOUT) -> Any:
    """A signed GET; returns the parsed JSON answer."""
    keys = None
    if group_id is None or group_key is None:
        keys = load_keys()
        group_id, group_key = keys["group_id"], keys["group_key"]
    gid, gkey = binascii.a2b_hex(group_id), binascii.a2b_hex(group_key)
    date = http_date()
    auth, _ = sign("GET", host, resource, date, gid, gkey)
    try:
        response = requests.get(
            f"http://{host}{resource}", timeout=timeout,
            headers={"Accept": ACCEPT, "User-Agent": USER_AGENT, "Host": host,
                     "Date": date, "Authorization": auth})
    except requests.RequestException as e:
        raise MieleLocalError(f"{host} could not be reached: {e}")
    if response.status_code == 404:
        raise MieleLocalError(
            f"{host} answered 404 for {resource}: it does not accept these keys "
            f"(it hides every path from a caller it does not know)")
    if not response.ok:
        raise MieleLocalError(f"{host} answered {response.status_code} for {resource}")
    raw = _body_of(response, gkey)
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise MieleLocalError(f"{host} sent something that is not JSON for {resource}; "
                              f"the keys are probably wrong")


def find_host(fab: str, near: str, group_id: str, group_key: str) -> Optional[str]:
    """The address of the appliance with serial number `fab`, searched in the /24 around
    `near` (its last known address). For when the router gave it a new address. None if it
    is not there (switched off at the wall, or out of WiFi range)."""
    from concurrent.futures import ThreadPoolExecutor

    prefix = near.rsplit(".", 1)[0]

    def speaks_miele(host: str) -> Optional[str]:
        try:
            response = requests.get(f"http://{host}/", timeout=1.5,
                                    headers={"Accept": ACCEPT, "User-Agent": USER_AGENT})
        except requests.RequestException:
            return None
        return host if "vnd.miele" in response.headers.get("Content-Type", "") else None

    with ThreadPoolExecutor(max_workers=64) as pool:
        candidates = [h for h in pool.map(speaks_miele, (f"{prefix}.{n}" for n in range(1, 255))) if h]
    for host in candidates:
        try:
            if fab in get(host, "/Devices/", group_id, group_key, timeout=5):
                return host
        except MieleLocalError:
            continue        # another Miele appliance, with other keys
    return None


def probe(host: str) -> Dict[str, Any]:
    """What an appliance answers without any key. Changes nothing."""
    out: Dict[str, Any] = {"host": host}
    for name, resource in (("root", "/"), ("devices", "/Devices/"),
                           ("commissioning", "/Security/Commissioning/")):
        try:
            response = requests.get(f"http://{host}{resource}", timeout=TIMEOUT,
                                    headers={"Accept": ACCEPT, "User-Agent": USER_AGENT})
            out[name] = {"status": response.status_code,
                         "allow": response.headers.get("Allow"),
                         "content_type": response.headers.get("Content-Type")}
        except requests.RequestException as e:
            out[name] = {"error": str(e)}
    return out


def _put_unsigned(host: str, resource: str, body: bytes, headers: Dict[str, str],
                  https_first: bool = False) -> requests.Response:
    """A PUT without signature, as used before an appliance has keys. On its own setup
    network an appliance serves HTTPS with a self-signed certificate, on the home network
    plain HTTP; both are tried, and the first answer that is not a failure wins."""
    last: Optional[requests.Response] = None
    error: Optional[Exception] = None
    for scheme in (("https", "http") if https_first else ("http", "https")):
        try:
            # verify=False: the appliance's certificate is self-signed; the keys sent here
            # are what will authenticate it from now on.
            response = requests.put(f"{scheme}://{host}{resource}", data=body, headers=headers,
                                    timeout=TIMEOUT, verify=False)
        except requests.RequestException as e:
            error = e
            continue
        if response.ok:
            return response
        last = response
    if last is not None:
        return last
    raise MieleLocalError(f"{host} could not be reached: {error}")


def push_wifi(host: str, ssid: str, psk: str, security: str = "WPA2") -> int:
    """Tell an appliance on its own setup network which WiFi to join. It then closes its
    access point and joins. The password goes to the appliance only and is not stored."""
    body = json.dumps({"SSID": ssid, "Sec": security, "Key": psk}).encode("utf-8")
    response = _put_unsigned(host, "/WLAN/", body, https_first=True, headers={
        "Content-Type": CONTENT_TYPE, "Accept": "application/vnd.miele.v1 + json",
        "User-Agent": USER_AGENT})
    if not response.ok:
        raise MieleLocalError(f"{host} refused the WiFi settings with {response.status_code}")
    return response.status_code


def commission(host: str, group_id: str, group_key: str, https_first: bool = False) -> int:
    """Push a GroupID and GroupKey to an appliance in registration mode.

    This REPLACES the household keys, so the Miele app loses access until it is
    paired again. The caller saves the keys before calling, because an appliance
    that took them and an answer that was lost would leave it locked to a key
    nobody has.
    """
    if not keys_valid(group_id, group_key):
        raise MieleLocalError(
            f"refusing to send malformed keys (GroupID {len(group_id)} characters, "
            f"GroupKey {len(group_key)}; want {GROUP_ID_BYTES * 2} and {GROUP_KEY_BYTES * 2} hex): "
            f"the appliance does not check them and would lock itself out")
    body = json.dumps({"GroupKey": group_key, "GroupID": group_id}).encode("utf-8")
    response = _put_unsigned(host, "/Security/Commissioning/", body, https_first=https_first,
                             headers={"Content-Type": "application/json",
                                      "Accept": "application/json", "User-Agent": USER_AGENT,
                                      "Authorization": PAIRING_AUTH})
    if response.status_code in (403, 404):
        # 404: the path is hidden. 403: the gate is there and shut, which is what an
        # appliance that is already commissioned answers outside registration mode.
        raise MieleLocalError(
            f"{host} answered {response.status_code}: the appliance is not in registration mode "
            f"(it is already commissioned, and the commissioning gate stays shut until "
            f"Miele@home is set up again at its own panel). Nothing was changed")
    if not response.ok:
        raise MieleLocalError(f"{host} refused the keys with {response.status_code}: "
                              f"{response.text[:200]}")
    return response.status_code


# --- command line -----------------------------------------------------------------------------

def _print_probe(host: str) -> None:
    answer = probe(host)
    print(f"{host}:")
    for name in ("root", "devices", "commissioning"):
        value = answer.get(name, {})
        if "error" in value:
            print(f"  {name:<14} unreachable: {value['error'][:80]}")
        else:
            extra = f", Allow: {value['allow']}" if value.get("allow") else ""
            print(f"  {name:<14} HTTP {value['status']}{extra}")
    print("  (404 everywhere is normal: the appliance hides its API from unsigned callers)")


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ippolit.collectors.miele_local",
        description="The Miele washer and dryer over the local network, without the cloud.")
    parser.add_argument("command", choices=["probe", "commission", "devices", "keys", "softap", "wifi"])
    parser.add_argument("--ssid", help="softap: the home WiFi the appliance should join")
    parser.add_argument("--security", default="WPA2", help="softap: WPA2 (default)")
    parser.add_argument("--host", help="the appliance's address, e.g. 192.168.1.167")
    parser.add_argument("--name", default="", help="a name for the appliance in the key file")
    parser.add_argument("--json", action="store_true", help="machine readable")
    parser.add_argument("--reuse-keys", action="store_true",
                        help="commission with the keys already saved, instead of new ones "
                             "(use for the second appliance of the same household)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        if args.command == "keys":
            data = load_keys()
            print(f"key file: {keys_file()}")
            print(f"  GroupID  {data['group_id']}")
            print(f"  GroupKey {redact(data['group_key'])}")
            for host, when in (data.get("appliances") or {}).items():
                print(f"  commissioned: {host} on {when}")
            return 0

        if not args.host:
            raise MieleLocalError(f"{args.command} needs --host, e.g. --host 192.168.1.167")

        if args.command == "probe":
            if args.json:
                print(json.dumps(probe(args.host), indent=2))
            else:
                _print_probe(args.host)
            return 0

        if args.command == "wifi":
            # Second half of softap alone, for an appliance that already took the keys.
            if not args.ssid:
                raise MieleLocalError("wifi needs --ssid, the name of the home WiFi")
            if not sys.stdin.isatty():
                raise MieleLocalError("wifi asks for the WiFi password, so it has to run in "
                                      "your own terminal")
            import getpass
            psk = getpass.getpass(f"Password of the WiFi '{args.ssid}' (not stored, not shown): ")
            status = push_wifi(args.host, args.ssid, psk, args.security)
            del psk
            print(f"Accepted (HTTP {status}). The appliance now leaves its own network and "
                  f"joins '{args.ssid}'; give it a minute.")
            return 0

        if args.command == "softap":
            # On the appliance's own setup network: keys first, WiFi second. Keyed before it
            # ever reaches the home network, it cannot be claimed by anything else first.
            if not args.ssid:
                raise MieleLocalError("softap needs --ssid, the name of the home WiFi")
            if not sys.stdin.isatty():
                raise MieleLocalError("softap asks for the WiFi password, so it has to run in "
                                      "your own terminal")
            import getpass
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            if keys_file().exists():
                data = load_keys()
                group_id, group_key = data["group_id"], data["group_key"]
                print(f"Using the saved keys (GroupID {group_id}).")
            else:
                group_id, group_key = generate_keys()
                data = {"group_id": group_id, "group_key": group_key, "appliances": {}}
                print(f"New keys saved to {save_keys(data)} (GroupID {group_id}).")
            psk = getpass.getpass(f"Password of the WiFi '{args.ssid}' (not stored, not shown): ")
            print(f"1/2 sending the keys to {args.host} ...")
            status = commission(args.host, group_id, group_key, https_first=True)
            print(f"    accepted (HTTP {status})")
            data.setdefault("appliances", {})[f"softap:{args.name or args.host}"] = \
                dt.datetime.now().isoformat(timespec="seconds")
            save_keys(data)
            print(f"2/2 sending the WiFi settings for '{args.ssid}' ...")
            status = push_wifi(args.host, args.ssid, psk, args.security)
            del psk
            print(f"    accepted (HTTP {status}). The appliance now leaves its own network "
                  f"and joins '{args.ssid}'; give it a minute.")
            return 0

        if args.command == "devices":
            answer = get(args.host, "/Devices/")
            print(json.dumps(answer, indent=2, ensure_ascii=False))
            return 0

        # commission
        if args.reuse_keys:
            data = load_keys()
            group_id, group_key = data["group_id"], data["group_key"]
            print(f"Using the saved keys (GroupID {group_id}).")
        else:
            data = {}
            if keys_file().exists():
                data = load_keys()
                print(f"NOTE: {keys_file()} already holds keys for "
                      f"{', '.join((data.get('appliances') or {})) or 'no appliance'}.\n"
                      f"      New keys are made now; the old ones stop working. "
                      f"Use --reuse-keys to keep them.")
            group_id, group_key = generate_keys()
            print(f"New keys: GroupID {group_id}, GroupKey {redact(group_key)}")
        # Saved BEFORE the appliance is told, so a lost answer cannot lose the key.
        data = {**data, "group_id": group_id, "group_key": group_key,
                "appliances": dict(data.get("appliances") or {})}
        path = save_keys(data)
        print(f"Saved to {path} (only you can read it).")
        print(f"Sending them to {args.host} ...")
        status = commission(args.host, group_id, group_key)
        data["appliances"][args.host] = dt.datetime.now().isoformat(timespec="seconds")
        if args.name:
            data.setdefault("names", {})[args.host] = args.name
        save_keys(data)
        print(f"The appliance accepted the keys (HTTP {status}).")
        print(f"Check with: python -m ippolit.collectors.miele_local devices --host {args.host}")
        return 0
    except MieleLocalError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
