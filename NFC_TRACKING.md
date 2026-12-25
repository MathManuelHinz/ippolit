# Tracking with NFC tags

Tap your phone on a small NFC sticker (e.g. at the toothbrush holder) and the
phone sends a request to the ippolit API. NFC (Near Field Communication) is
the same technology used for paying with the phone.

## What you need

- **NFC tags**: stickers of type NTAG213 or NTAG215, a few cents each.
  On metal surfaces (e.g. a coffee machine) use "anti-metal" / "on-metal"
  tags; normal tags don't work there.
- **An automation app on the phone**:
  - Android: **MacroDroid** (free tier is enough) or **Tasker**
  - iPhone: the built-in **Shortcuts** app
- **The phone must reach the PC** running ippolit (see [Network](#network)).

## What gets tracked

Both can happen several times a day, so every tap **adds** to today's data
instead of setting it.

| Tag | Data type | Kind | Effect of one tap |
|---|---|---|---|
| Toothbrush holder | `zp` (ID 14) | scalar, count | today's value + 1 |
| Sink | `hw` (ID 44, hand wash) | scalar, count | today's value + 1 |
| Coffee, 100 mg | `caffeine` (ID 2) | array, mg | append `100` to today's list |
| Coffee, 95 mg | `caffeine` (ID 2) | array, mg | append `95` to today's list |

For caffeine, either use **two tags** (one per dose, simplest: tap and done)
or **one tag** that shows a choice of 100 / 95 (MacroDroid: *Option Dialog*
action; iPhone Shortcuts: *Choose from Menu*).

## Option B: `quick` endpoint (recommended)

The server does the work, so every tag is a single fixed request:

```
POST http://<PC-IP>:8008/api/v1/quick/zp                  # zp + 1
POST http://<PC-IP>:8008/api/v1/quick/hw                  # hand wash + 1
POST http://<PC-IP>:8008/api/v1/quick/caffeine?value=100  # append 100 mg
POST http://<PC-IP>:8008/api/v1/quick/caffeine?value=95   # append 95 mg
```

- scalars (`zp`, `shit_count`, ...): add `value` (default 1)
- arrays (`caffeine`, `pushups`, `pullups`, ...): append `value` (required), never replace
- booleans (`shower`, `shave`, ...): set to done; for a routine task (see Tasks in the
  README) this ticks its open task

It uses names instead of IDs and the server's date (Europe/Berlin; a day starts at
04:00, so a tap at 01:30 still counts for the day before), so the phone never has to
format a date or handle JSON and needs no request body.
Optional `?entry_date=YYYY-MM-DD` books it on another day. All endpoints are
listed at `http://<PC-IP>:8008/docs` under *Quick Entry*.

Test from the PC:

```bash
curl -X POST localhost:8008/api/v1/quick/zp
curl -X POST "localhost:8008/api/v1/quick/caffeine?value=100"
```

## Option A: do the counting on the phone (without the quick endpoint)

The current API can only **set** a day's value, so the phone has to read
the old value first. `<today>` is today's date as `YYYY-MM-DD`.

### `zp`

1. `GET http://<PC-IP>:8008/api/v1/entries/scalar/14/<today>` and read
   `value` from the JSON response.
2. If the response is **404** (no entry yet, normal for the first brushing
   of the day), use 0 as the old value.
3. `POST` the same URL with the JSON body `{"value": <old value + 1>}`.

### `caffeine`

1. `GET http://<PC-IP>:8008/api/v1/entries/array/2/<today>` and read the
   `values` list, e.g. `[95.0, 100.0]`.
2. If the response is **404**, start with an empty list.
3. `POST` the same URL with the **whole** list plus the new dose:
   `{"values": [95, 100, 100]}`.

**Careful:** the POST replaces the entire day's list. If step 1 fails and
the automation still posts `[100]`, all earlier caffeine entries of that day
are gone. Make the automation stop on any error other than 404.

Downsides of option A overall: several steps with variables and JSON
handling in the app, and two taps at the same moment can lose an entry.

## Phone setup

### Android (NFC Tools): request stored on the tag

Here the request itself is written onto the tag, so no automation has to be
set up per tag; any Android phone with the apps installed runs it.

- **NFC Tools PRO** (paid) to write the tag: HTTP requests are only in the
  PRO version.
- **NFC Tasks** (free) to run it: without it, tapping a tag with tasks does
  nothing.

Writing a tag:

1. NFC Tools PRO → **Tasks** → **Add a task** → **Network** → **HTTP POST**
   request.
2. URL: one from the [list above](#option-b-quick-endpoint-recommended),
   e.g. `http://192.168.1.135:8008/api/v1/quick/caffeine?value=100`. Either
   keep `?value=...` in the URL and leave the POST parameters empty, or put
   `value` = `100` into the POST parameters (both work).
3. Optional: add a **Vibrate** or **Toast** task after it as feedback.
4. **Write** → hold the phone to the tag.

Notes:

- Write one tag per action (`zp`, caffeine 100, caffeine 95).
- An NTAG213 (144 bytes) holds one request like the above. For more tasks per
  tag use NTAG215 or NTAG216.
- If your NFC Tools version also offers **Lock tag** under *Other*: don't,
  until it works. A locked tag can never be rewritten (e.g. when the PC's IP
  changes).
- NFC Tasks is Android-only; on an iPhone use Shortcuts (below).

### Android (MacroDroid)

One macro per tag:

1. Add macro → **Trigger**: *NFC Tag* → scan the sticker once to register it.
2. **Action**: *HTTP Request*
   - Option B: method `POST`, URL from the list above, no body.
   - Option A: a GET request saving the response to a variable, JSON
     parsing (0 / empty list on 404), then the POST. Insert today's date
     with MacroDroid's date magic text in `yyyy-MM-dd` format.
3. Optional: a *Vibrate* or *Notification* action as feedback, so you know
   the tap was counted.

Tasker works the same way: a profile with an NFC event and a task with
*HTTP Request*.

### iPhone (Shortcuts)

1. Shortcuts → **Automation** → **+** → **NFC** → scan the sticker.
2. Action **Get Contents of URL**: method `POST` (option B: no body needed).
3. Turn on **Run Immediately**, so it doesn't ask for confirmation each time.

## Network

- The container already publishes the API on all interfaces (port 8008), so
  on the home Wi-Fi the phone reaches it at `http://<PC-IP>:8008`.
- Find the PC's IP with `ip -4 addr`. Give the PC a **fixed IP** (DHCP
  reservation in the router), otherwise the URLs break when it changes.
- Test from the phone's browser: `http://<PC-IP>:8008/health`. If it doesn't
  load, check the PC's firewall for port 8008.
- Away from home: use a VPN like **Tailscale** and the PC's Tailscale IP.
  The API has **no login**, so never forward port 8008 to the internet.

## Checking that a tap worked

Watch the container log while tapping:

```bash
podman logs -f --since 5m ippolit_ippolit_1 2>&1 | grep -i quick
```

A working tap shows what was saved, then the request with `200 OK`:

```
INFO:     [ippolit.api.routes.quick] Quick entry: caffeine on 2026-11-05 is now [100.0, 95.0]
INFO:     192.168.1.42:51234 - "POST /api/v1/quick/caffeine HTTP/1.1" 200 OK
```

- **Nothing appears:** the request didn't reach the PC (NFC Tasks not
  installed, wrong IP, phone not on the home Wi-Fi, or the PC is off).
- **`400 Bad Request`:** an array type (caffeine) without `value`.
- **`404 Not Found`:** a typo in the data type name in the URL.
- **`405 Method Not Allowed`:** the tag sends GET instead of POST (e.g. a
  plain URL record that opens the browser).

## Limits and tips

- The **PC must be running** when you tap, otherwise the request is lost.
- The phone reads NFC only with the **screen on** (and usually unlocked).
- A tap counts every time: tapping twice by accident adds two entries.
  Feedback (vibration/notification) helps notice that.
- Phone cases are fine; hold the top/back of the phone (where the NFC antenna
  usually is) to the tag.
