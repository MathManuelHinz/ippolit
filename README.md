# Ippolit - Personal Daily Data Tracking System

A Python-based personal data tracking application with database storage and Python Shiny integration capabilities. Track three types of daily data: scalar values (weight), multi-valued arrays (caffeine consumption), and boolean tasks (dishes completed).

## Features

- **Three Data Types Support**:
  - **Scalar**: Single values per day (e.g., weight, sleep hours)
  - **Array**: Multiple values per day (e.g., caffeine doses, meals)
  - **Boolean**: Task completion per day (e.g., exercise, dishes)

- **FastAPI Backend**: Modern REST API with automatic documentation
- **SQLite Database**: Simple file-based storage with migration support
- **Python Shiny Integration**: Optimized data export for dashboard creation
- **Daily Layout Management**: Automatic empty entry creation and templates
- **Data Export**: Pandas-compatible formats (tidy/long and wide formats)

## The day starts at 04:00

All daily values follow one rule (`src/ippolit/day.py`): a day starts at 04:00 and lasts until
04:00 the next morning, so a weighing at 01:30 before sleeping, a coffee after midnight or a chore
ticked at 02:00 still counts for the day before. Quick/NFC entries, the API defaults, the tasks
(today, overdue, ticking off), the date fields of the website, the collectors and the TRMNL totals
all use it. Change the hour with `IPPOLIT_TRACKING_DAY_START_HOUR` (default 4). Clock times,
time series, the calendar (iCal) views and symptom start days stay on calendar dates.

## Quick Start

### 1. Installation

```bash
# Clone the repository
git clone <your-repo-url>
cd ippolit

# Create virtual environment with uv
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install in development mode
uv pip install -e .
```

### 2. Database Setup

```bash
# Run database migrations
alembic upgrade head

# Set up default data types
python -c "
from ippolit.services import DailyLayoutService
from ippolit.database import get_db
db = next(get_db())
service = DailyLayoutService(db)
service.setup_default_data_types()
print('Default data types created!')
"
```

### 3. Start the API Server

```bash
# Start the FastAPI server
python -m ippolit.api

# Or use uvicorn directly
uvicorn ippolit.api.app:app --reload
```

The API will be available at:
- **API Docs**: http://localhost:8008/docs
- **ReDoc**: http://localhost:8008/redoc
- **Health Check**: http://localhost:8008/health

### 4. Test the API

```bash
# Run the demo client
python examples/api_client_demo.py
```

## Project Structure

```
ippolit/
├── src/ippolit/           # Main package
│   ├── api/               # FastAPI application
│   │   ├── routes/        # API route handlers
│   │   ├── dependencies.py # Dependency injection
│   │   └── app.py         # Main FastAPI app
│   ├── models/            # SQLAlchemy ORM models
│   ├── schemas/           # Pydantic validation schemas
│   ├── services/          # Business logic layer
│   ├── database/          # Database connection & migrations
│   ├── utils/            # Utility functions
│   └── config.py         # Configuration management
├── migrations/           # Alembic database migrations
├── examples/            # Example usage scripts
└── tests/              # Test suite
```

## Usage Examples

### Basic Data Entry

```python
from datetime import date
from examples.api_client_demo import IppolitClient

client = IppolitClient()

# Add scalar data
client.add_scalar_entry("weight", date.today(), 72.5)

# Add array data  
client.add_array_entry("caffeine", date.today(), [50, 50, 100])

# Add task completion
client.add_task_entry("dishes", date.today(), True)
```

### Data Export for Python Shiny

```python
import pandas as pd

# Export in tidy format (good for plotting)
tidy_df = client.export_pandas_data(
    start_date=date(2025, 1, 1),
    end_date=date(2025, 1, 7),
    format="tidy"
)

# Export in wide format (good for tables)
wide_df = client.export_pandas_data(
    start_date=date(2025, 1, 1), 
    end_date=date(2025, 1, 7),
    format="wide"
)

# Get summary statistics
stats = client.get_summary_statistics(
    start_date=date(2025, 1, 1),
    end_date=date(2025, 1, 7)
)
```

## API Endpoints

### Data Types
- `POST /api/v1/data-types/` - Create new data type
- `GET /api/v1/data-types/` - List all data types
- `GET /api/v1/data-types/{id}` - Get specific data type

### Data Entries
- `POST /api/v1/entries/scalar/{data_type_id}/{date}` - Add/update scalar entry
- `POST /api/v1/entries/array/{data_type_id}/{date}` - Add/update array entry
- `POST /api/v1/entries/task/{data_type_id}/{date}` - Add/update task entry
- `GET /api/v1/entries/{type}/{data_type_id}/{date}` - Get specific entry
- `GET /api/v1/entries/{type}/{data_type_id}/range` - Get entries for date range

### Daily Views
- `GET /api/v1/daily/{date}/summary` - Get complete daily summary
- `POST /api/v1/daily/{date}/layout` - Create daily layout
- `POST /api/v1/daily/setup/defaults` - Set up default data types

### Python Shiny Export
- `GET /api/v1/export/pandas/{start_date}/{end_date}` - Export pandas-compatible data
- `GET /api/v1/export/summary-stats/{start_date}/{end_date}` - Get summary statistics
- `GET /api/v1/export/variable/{name}/{start_date}/{end_date}` - Export single variable

## Default Data Types

The system comes with these default trackable data types:

| Name | Type | Unit | Description |
|------|------|------|-------------|
| weight | scalar | kg | Daily body weight |
| caffeine | array | mg | Caffeine consumption throughout the day |
| dishes | boolean | - | Did dishes |
| exercise | boolean | - | Exercised today |
| sleep_hours | scalar | hours | Hours of sleep |
| water_intake | scalar | liters | Water intake |

## Python Shiny Integration

**Every value is shown in one place only.** A data type that has a tab of its own
(`OWN_TAB_DATA_TYPES` in `shiny_app.py`) is left out of the daily view, so the
"Automatic Values" box does not repeat it: the car values belong to the Car tab,
`washer_runs` / `dryer_runs` / `laundry_energy` to the Laundry tab,
`print_jobs` / `print_hours` / `print_filament` to the 3D printer tab,
`vacuum_runs` / `vacuum_minutes` / `vacuum_area` to the Vacuum tab, `kovaaks_runs`
to the KovaaK's tab and the sleep values to the Sleep tab. What is left in the box
are the values with no tab of their own: `weight`, `steps`, `resting_heart_rate`,
`vo2_max` and `temperature`.

The API is optimized for Python Shiny dashboards:

```python
# Example Shiny app structure
from shiny import App, ui, render
import pandas as pd
from examples.api_client_demo import IppolitClient

client = IppolitClient()

def server(input, output, session):
    @output
    @render.plot
    def weight_chart():
        # Get weight data
        df = client.export_variable_data("weight", start_date, end_date)
        # Create plot with matplotlib/plotly
        return create_weight_plot(df)
    
    @output 
    @render.table
    def daily_summary():
        # Get daily summaries
        df = client.export_pandas_data(start_date, end_date, format="wide")
        return df

app = App(ui.page(...), server)
```

## Daily Default Values

Scalars in `DAILY_DEFAULTS` (set in `.env` as `IPPOLIT_TRACKING_DAILY_DEFAULTS='{"<variable>": 1}'`,
e.g. a daily medication = 1) get that value on every day automatically. The API
writes it at startup and every hour for the last 7 days that have no value yet,
so days the PC was off are filled too. Change a day's value (e.g. to 0 for a
skipped dose) to override it; a set value is never replaced.

**Zeros on tracked days:** the values in `ZERO_FILL` (`src/ippolit/services/zero_fill_service.py`,
currently `caffeine`, `shit_count`, `pushups`, `pullups`) get 0 on every day that was tracked
(something logged by hand: a value of a variable not in `AUTOMATIC`, or a yes/no task done) but has
no value for them, from the variable's first recorded day on. The API does this with the daily
defaults (hourly, last 30 days); a day is filled the next morning (after 04:00). A value added
later adds to the 0 (quick entry) or is appended next to it (arrays). Past days were filled once on
2026-12-20; the state before is in
`~/datadisk/backups/ippolit-backup_prefilling/` (kept apart from the rotating backups).

## Air Quality (AirGradient)

`python -m ippolit.collectors.airgradient` (started by `start.sh`) polls the
local API of the indoor (AirGradient ONE) and outdoor (Open Air) monitors every
2 seconds and stores 7 signals at full resolution: CO2, PM2.5 (corrected) and
temperature (corrected) inside and outside, plus relative humidity inside.

- **Storage:** a separate `timeseries.db` (not in git) with the tables
  `timeseries` (one row per signal) and `timeseries_chunks` (one row per signal
  and 30-minute block, points stored as compressed binary).
- **Gaps:** on startup, the time since the last stored point (e.g. while the PC
  was off) is filled from the AirGradient cloud: about one point per minute
  where the cloud still has raw data, 5 or 60 minute averages for older periods.
  While running, the last 3 hours are checked hourly for holes longer than
  2 minutes (e.g. a monitor unreachable from the PC), which are filled the same
  way. Times when a monitor was off stay empty. Needs a token from https://app.airgradient.com/settings/place in `.env`:
  `IPPOLIT_TS_AIRGRADIENT_TOKEN=...`
- **Daily averages:** each signal's average per local day is written to the main
  database as scalar data type `<name>_daily_avg` (e.g. `co2_inside_daily_avg`),
  updated at startup and hourly. They are only shown in the Charts tab, not in
  the daily view.
- **API:** `GET /api/v1/timeseries/` and
  `GET /api/v1/timeseries/{name}/points?start=...&end=...&bucket=<seconds>`
- **Website:** the "Timeseries" tab (formerly "Air Quality"; it also offers other timeseries such as heart rate).

## Google Health (Fitbit / Pixel Watch)

`python -m ippolit.collectors.google_health` syncs data from the Google Health
API. It runs automatically on every TRMNL refresh (every 15 minutes) and can
be run by hand, e.g. with `--since 2026-01-01` for older data.

- **Daily values** (scalar data types): `weight`, `steps`, `resting_heart_rate`,
  `heart_rate_daily_avg` (charts only), `sleep_hours`, `sleep_hours_actual`,
  `sleep_phase_deep` / `_light` / `_rem` (hours), `sleep_start` (bedtime as
  hours after the previous midnight, 24.5 = 00:30) and `sleep_end` (wake-up
  time, 7.25 = 07:15). Sleep counts for the day you woke up. Weight is the first
  measurement of the day; weighing before 04:00 counts for the previous day.
  Every sync reads the last 14 days again, since the scale's app (Withings via
  Health Connect) can pass a measurement on to Google days later.
- **Heart rate** at full resolution (about one reading every 2 s) as timeseries
  `heart_rate` in `timeseries.db`; the last 30 days are fetched the first time.
- **Manual values win:** the sync updates only values it wrote itself (today's
  steps, a night once it is processed). Values entered or changed by hand are
  kept, unless `--overwrite` is given.
- **Login:** needs an OAuth "Desktop app" client of a Google Cloud project with
  the Google Health API enabled, saved as `~/.config/ippolit/google_client_secret.json`.
  Log in with `python -m ippolit.collectors.google_health --login` (opens the
  browser). While the app is in "Testing" mode, the login expires after 7 days;
  the TRMNL screen then shows "Google login needed".
- **Sync problems:** Google sometimes fails a single request (e.g. a 503), and the
  next sync works again. The TRMNL screen therefore shows "Google not reachable"
  only after an hour without a fully successful sync
  (`IPPOLIT_GOOGLE_NOTICE_DELAY_MINUTES`, default 60); "Google login needed" is
  shown at once. The log still has every failed request.
- **Sleep tab:** the night's values have a tab of their own: last night with its
  phases, the phases of each night as stacked bars with the total and the time
  actually asleep on top, bedtime and wake-up as clock times, and a table of
  every night. Timeframe 14, 30, 90 or 365 nights.
- Not available in the Google Health API: readiness, sleep score and cardio load.

## KovaaK's Aim Trainer

Runs of KovaaK's are kept in a separate database `kovaaks.db` (not in git),
one row per "... Stats.csv" file of the game.

- **Import:** in the website's "KovaaK's" tab, choose the game's stats folder
  (on the PC with the browser, usually
  `C:\Program Files (x86)\Steam\steamapps\common\FPSAimTrainer\FPSAimTrainer\stats`).
  The browser uploads the folder, and only files not imported before are stored.
  Each file is stored whole (compressed), so the values can be parsed again later
  (`KovaaksService.reparse_all()`).
- **Plot:** score in percent of your best score of that challenge and accuracy
  (hits / shots) over time (date and time of each run), for up to 8 chosen
  challenges, or all tracking or all flick challenges at once (the 8 most played
  in color, the others gray). A challenge is "flick" if it takes under 3 shots
  per kill; the scenarios of the Viscose benchmark get the type of their category
  instead (Control/Reactive Tracking: tracking, Flick Tech/Click Timing: flick).
- **Viscose S2 tab:** the 39 scenarios of the Viscose Benchmarks S2, difficulty
  "Easier" (`BENCHMARK` in `kovaaks_service.py`, taken from the benchmark's
  sheet, in its order with category and subcategory). Runs come from the same
  stats folder (it can be imported in this tab too); names are matched ignoring
  case. Shows the chosen scenarios over time (score or % of your best, and
  accuracy), a small chart per scenario of the benchmark, and an overview with
  tries, best score and last play. Ranks of the benchmark are not shown.
  - **Per subcategory (radar):** the best scores on the benchmark's scale (its 9
    score targets as equal steps: 0 % = no score, 100 % = the highest target;
    unplayed scenarios count as 0), averaged per subcategory. Switchable to show
    the score of the last run of each scenario on top of it.
  - **Average per day:** all runs of the benchmark's scenarios of a day (starting
    at 04:00), each in % of the best score of its scenario.
- **Complete runs per day:** scalar `kovaaks_runs` in the main database, the
  number of full passes through the VT Novice playlist (`PLAYLIST` in
  `kovaaks_service.py`; replaying a challenge in between is fine, a break of
  30 minutes ends a pass; a pass started before 04:00 counts for the previous
  day). Updated after each import and at API startup; shown under "Automatic
  Values".
- **API:** `POST /api/v1/kovaaks/runs` (multipart, field `files`),
  `GET /api/v1/kovaaks/files`, `GET /api/v1/kovaaks/scenarios`,
  `GET /api/v1/kovaaks/runs?scenario=...`, `GET /api/v1/kovaaks/benchmark`,
  `GET /api/v1/kovaaks/benchmark/days`
- **Kills and run length:** read from each stats file (`Kills:`, and `Challenge Start:`
  against the file name's end time); `GET /runs` returns `kills` and `seconds` per run.
  New columns are filled from the stored files at the start of ippolit.

### Coaching (goals, day measure, practice time)

For the aim coaching (done by a Claude session on the Windows PC, which talks to the API):

- **Goals:** one scenario, one cue and target numbers (score, accuracy, at least so many
  kills), usually for about two weeks; table `kovaaks_goals` in `kovaaks.db`. Accuracies
  are fractions (0.65 = 65 %). Start values (baseline) can be given; missing ones are
  measured from the last three days with 3+ runs before the first day.
  `GET /api/v1/kovaaks/goals[?active=true]` (each with baseline, latest day, the judged day,
  `met` per target, `all_met`, all days since the start), `POST /api/v1/kovaaks/goals`,
  `PATCH /api/v1/kovaaks/goals/{id}` (send `ended_on` to end a focus),
  `DELETE /api/v1/kovaaks/goals/{id}` (for mistakes; ending keeps the history).
- **Day measure:** a day of a scenario (from 04:00) is judged by the middle (median) of
  its first three runs, for score, accuracy and kills each; the best run is shown for
  comparison only. A day with fewer runs is marked `complete: false` and not counted.
  Targets are checked against the latest complete day. `GET /api/v1/kovaaks/daily?scenario=&days=`.
- **Practice time:** per week (Monday to Sunday) the minutes in sittings (first run's start
  to last run's end; a break of more than `IPPOLIT_KOVAAKS_SESSION_GAP_MIN` = 10 starts a
  new sitting), the minutes in runs alone, sittings and runs, against
  `IPPOLIT_KOVAAKS_WEEKLY_BUDGET_MIN` = 75 (a ceiling as much as a target).
  `GET /api/v1/kovaaks/practice?weeks=8`.
- **Website (KovaaK's tab):** a card per current goal (cue, start, latest counted day,
  target; green when reached) and the practice per week at the top; *New coaching goal*
  below them adds one, *End focus* and *Remove* on the card. The chart draws each day's
  measure as a diamond (hollow: fewer than three runs) for up to three challenges, a
  dotted line where a focus started (and ended) and its targets as dashed lines; the
  Viscose S2 chart does the same.

## Car (Pleos Vehicle Data API)

`src/ippolit/collectors/pleos.py` reads the car (Hyundai, Kia or Genesis, Europe
only) through the Pleos Vehicle Data API into a separate database `car.db` (not
in git). It runs inside the API: at startup and then every hour.

- **Key:** `pleos_cred.json` (`client_id`, `client_secret` from the Pleos Playground,
  "My Vehicle Data API"; not in git). Brand and car are found out from the key.
- **Battery level:** every hour, the state of charge, plug and charging state and
  the odometer (table `car_readings`). The API returns what the car last reported
  to the manufacturer (it does not wake the car), so `reported_at` says when the
  values are from.
- **Trips:** the driving data of the last 7 days (table `car_trips`, with start,
  duration and distance; each trip also stored whole). The API has trip data only
  from about a day after the key was issued.
- **Daily values** in the main database ("Automatic Values"): `car_distance` (km,
  from the odometer), `car_battery` (battery level at the end of the day) and
  `car_charged` (yes if the car reported charging or its battery level rose by
  2 % or more). Like weighing, something before 04:00 counts for the previous day.
- **By hand:** `python -m ippolit.collectors.pleos`
- **Car tab:** current battery level, plug and charging state, odometer and when the
  car last reported; the battery level over time (from the hourly readings), km per
  day and the days it charged (the daily values), and a table of the trips.
- **API (read only):** `GET /api/v1/car/status`, `GET /api/v1/car/readings?days=30`
  (only polls with a new report unless `changes_only=false`), `GET /api/v1/car/trips?days=30`

## Dictated notes

The `dictate` tool (in the local-llm-agent folder, `voice/dictate`) records a
note at the PC, transcribes it locally and lets the local language model tidy
and summarise it. After each note it sends the texts to ippolit, which keeps
them in a separate database `notes.db`; the audio stays in the tool's folder.
Notes can also be recorded on the phone in the Notes tab (see *Voice notes from
the phone* below).

- **API:** `PUT /api/v1/notes/{key}` stores a note or replaces the one with the
  same key (the key is the tool's folder name, so sending a note again after a
  new clean-up updates it); `GET /api/v1/notes?days=&q=&full=` lists them newest
  first with their summaries (`full=true` adds the tidied text and the raw
  transcript); `GET /api/v1/notes/{id}`; `DELETE /api/v1/notes/{id}` removes it
  from ippolit only.
- **Notes tab:** one card per note with title, time, length and summary; the
  tidied text and the raw transcript are folded away below. Search looks in
  title, summary, text and transcript.
- **The texts are shown as plain text:** summaries are written by a language
  model, so headings and bullets are laid out by ippolit itself and nothing in
  a note is ever taken as HTML.
- `dictate sync` sends all notes again (for notes made while ippolit was down).
- **Merging:** tick two or more notes in the Notes tab and press *Merge selected*
  (a title is optional). The local language model writes one summary for all of
  them (later notes win where they disagree); the merged note's tidied text and
  transcript hold the original texts, oldest first, each under a heading with
  its title and time. The notes themselves stay unchanged in `notes.db` but are
  hidden from the list and the search. *Undo merge* on the merged note shows
  them again and removes the merged note; deleting a merged note does the same.
  A merged note can be merged again; undo the outer merge first.
  API: `POST /api/v1/notes/merge` `{"ids": [..], "title": null}` (waits for the
  model), `POST /api/v1/notes/{id}/unmerge`, `GET /api/v1/notes?merged=true`
  also lists the hidden notes. `dictate` sending a hidden note again keeps it
  hidden; the merged note keeps the text it had when it was merged.
- **The language model:** the llama-server router of the local-llm-agent folder
  at `IPPOLIT_LLM_URL` (default `http://127.0.0.1:8080`). A model that is loaded
  is always used, so nothing running is swapped out; with none loaded it asks
  for `IPPOLIT_LLM_MODEL` (default `mistral5-nano`). The container runs in the
  host network (`network_mode: host` in `docker-compose.yml`) so that 127.0.0.1
  is the PC; after changing the compose file: `systemctl --user stop ippolit`,
  `podman-compose down`, `podman-compose up --no-start`, `systemctl --user start ippolit`.
- **Voice notes from the phone:** the *New voice note* card at the top of the
  Notes tab records in the browser (*Record*, then *Stop and send*) or takes a
  recording from another app (*Choose a recording...*). Recording in the browser
  needs a secure page: the tailnet address `https://<pc>.<tailnet>.ts.net`
  (served by `tailscale serve`) or `localhost`; the plain `http://<ip>:8050`
  only offers the file choice. The screen is kept on while recording.
  The upload goes to `POST /api/v1/notes/audio` (multipart `file`, optional
  `name` and `recorded_at`), which puts it whole into `voice_inbox/`
  (`IPPOLIT_NOTES_INBOX`, max `IPPOLIT_NOTES_MAX_AUDIO_MB` = 200) as
  `<YYYY-mm-dd_HHMMSS>[_name].<ext>`, the time the recording started. On the PC
  the systemd user unit `dictate-inbox.path` sees it and runs `dictate inbox`,
  which makes a note of it (sent here as usual) and keeps the file in the note's
  folder. A file it cannot read goes to `voice_inbox/failed/` with a
  `.error.txt`; the card shows it with *Try again* and *Discard* (moves it to
  `failed/discarded/`, nothing is deleted).
  API: `GET /api/v1/notes/inbox` (pending and failed),
  `POST /api/v1/notes/inbox/failed/{file}/retry`, `.../discard`.

## Robot vacuum (MOVA, through its cloud)

`src/ippolit/collectors/mova.py` asks the MOVAhome cloud every 60 seconds what
the robot does and records every cleaning run in a separate database
`vacuum.db`. The robot has no local protocol, so this depends on MOVA's cloud;
the protocol is reverse engineered (Gladys-Mova, Tasshack/dreame-vacuum) and can
break when MOVA changes it.

- **Reading only:** the module can log in, list the robots and read properties.
  It has no code to start, pause or send the robot anywhere (a test checks that).
- **Setup:** `python -m ippolit.collectors.mova setup` asks for the MOVAhome user
  name and password and stores the password only hashed, the way the app sends
  it; `--from FILE` takes the stored login of another tool instead. Written to
  `~/.config/ippolit/mova.json` (mode 0600, not in git). ippolit logs in by
  itself and keeps tokens of its own.
- **Runs** (table `vacuum_runs`): start, end, the robot's own cleaning minutes
  and area, battery at start and end, error code, what it did when the run ended.
  A run is on while the robot cleans or has an unfinished task, so washing the
  mop in between does not split it. A run first seen while cleaning starts at
  "now minus the robot's minutes". `not seen` = ippolit was away when it ended.
- **Lifetime counters:** each run also keeps the robot's count of cleanings,
  total minutes and total area at start and end. They are not used yet; once a
  few runs are recorded they show whether the count can be trusted to find runs
  that happened while ippolit was not running.
- **Daily values**, on the day a run started (a day begins at 04:00):
  `vacuum_runs`, `vacuum_minutes`, `vacuum_area` (m²). A run under 2 minutes and
  under 1 m² is listed but not counted.
- **Days nobody watched stay empty** (table `vacuum_watch`): 0 runs is written
  only for a day on which the robot answered for at least 12 h (today: half of
  the time since 04:00). A robot that is asleep or offline does not answer.
- **Vacuum tab:** state and battery now, lifetime totals, life left of brushes
  and filter, runs and area per day or week, the list of runs.
  API: `GET /api/v1/vacuum/status`, `/vacuum/runs`.
- **By hand:** `python -m ippolit.collectors.mova` prints the current status.
- **Not checked yet:** no cleaning run has been recorded so far, so how the
  robot reports the stages of a real run (task_status, mop washing, the end) is
  taken from the community projects, not seen.

## 3D printer (Bambu Lab, local network)

`src/ippolit/collectors/bambu.py` follows the Bambu Lab printer directly on the
LAN and records every print job in a separate database `printer.db` (tables are
created by themselves). The printer runs an MQTT broker of its own (port 8883,
TLS, user `bblp`, password = the LAN access code on its screen) and reports its
whole status there; Bambu's cloud is not used. Like the washer it only knows
what it does right now, so jobs are recorded live while the API runs.

- **Reading only:** the one message sent to the printer is the request for its
  status. Nothing starts, stops or changes a print.
- **Setup:** `python -m ippolit.collectors.bambu setup --host 192.168.1.95 --from-studio`
  takes serial number and access code from Bambu Studio's settings on this PC
  (without `--from-studio` it asks for the code) and writes
  `~/.config/ippolit/bambu.json` (mode 0600, not in git). It also copies Bambu
  Lab's certificate authorities (`printer.cer` of Bambu Studio) to
  `~/.config/ippolit/bambu_ca.pem`: before every login the collector checks that
  the device at the address shows a certificate signed by Bambu Lab **with this
  serial number**, so the access code is never sent to anything else.
- **Jobs** (table `print_jobs`): name, start and end, progress, layers, nozzle
  and bed temperature, nozzle, result (`finished`, `failed`, `cancelled`,
  `not seen` = ended while ippolit was away, `switched off` = the printer went
  away in the middle), and the spools it printed from. A job first seen while it
  already prints gets an estimated start (from progress and remaining time,
  without the heating before the first layer; marked `start_estimated`).
- **Filament** is an estimate: the printer reports what is left on a tagged
  spool in whole percent, so grams move in steps of 10 g for a 1 kg spool, and a
  print too small to move the percent has no figure (not 0 g). Spools without a
  tag give no figure either.
- **State changes** (table `printer_states`): every change of state, job or
  stage, with the full status report.
- **Daily values** in the main database, on the day a job started (a day begins
  at 04:00): `print_jobs` (jobs shorter than 2 minutes are not counted),
  `print_hours` and `print_filament` (g, only on days with a known figure).
- **Days nobody watched stay empty** (table `printer_watch`): a day is written
  as 0 jobs only if the collector knew what the printer did for at least 12 h
  (today: half of the time since 04:00). That is the case while it is connected,
  and also while the printer is switched off: then nothing answers with its
  serial number anywhere in the /24 while the router does answer. If the PC
  itself is offline, the time does not count.
- **Address changes:** if the printer does not answer, the /24 is searched for
  its serial number every 10 minutes and the new address is saved.
- **3D printer tab:** state, temperatures and spools now; jobs and hours per day
  or week; the list of jobs. API: `GET /api/v1/printer/status`, `/printer/jobs`.
- **By hand:** `python -m ippolit.collectors.bambu` prints the current status.
- **Not checked yet:** the code for a cancelled print (HMS 0300-400C) is from
  memory, so a cancelled job may show as `failed`; and models that only send
  changes (P1, A1) are handled but were never tried, only the P2S.

## Doors (Zigbee contact sensors)

Door sensors (SONOFF SNZB-04P) talk Zigbee to a USB dongle (SONOFF Dongle Plus MG24).
Zigbee2MQTT turns their messages into MQTT, and a thread of the API
(`src/ippolit/collectors/zigbee.py`) follows the broker on `127.0.0.1:1883`. It records every
opening and closing, plus each sensor's battery and signal, in `doors.db`. The broker and
Zigbee2MQTT run in podman containers of their own; their setup is in [zigbee/README.md](zigbee/README.md).

- `contact: true` from a sensor means closed (the magnet is near). A tilted door counts as open.
- Zigbee2MQTT keeps the last message of each device in the broker (`retain`). After a restart,
  ippolit therefore learns the current state of every door at once. A change it only learns that
  way is marked **seen late**: its time is when the sensor last spoke, and changes in between are
  missed.
- Sensors are kept by their IEEE address. Renaming one in Zigbee2MQTT keeps its history.
- Website: the **Doors** tab shows each door's state, battery and signal, when it was open, the
  time open per day, and every change. The **Timeseries** tab shades the times a door was open and
  draws a line at each change (checkbox "Mark when doors were open").
- API: `GET /api/v1/doors/status`, and `GET /api/v1/doors/events?days=7` (or
  `start`/`end`/`door`/`sensor_id`/`limit`). Times are in UTC. An opening carries `open_seconds`.
- Settings: `IPPOLIT_ZIGBEE_URL` (default `sqlite:///./doors.db`), `IPPOLIT_ZIGBEE_MQTT_HOST`,
  `IPPOLIT_ZIGBEE_MQTT_PORT`, `IPPOLIT_ZIGBEE_BASE_TOPIC`, and `IPPOLIT_ZIGBEE_ENABLED`.
- **Presence signals** such as "Manuel indoors" are worked out from one door (here the front
  door; the loggia door never changes it). A signal starts at a state set by hand. Each opening of
  its door flips it, at the moment of the opening, except openings marked **not leaving**. The
  Doors tab lists the openings with a checkbox for that mark, and has buttons "Indoors now" and
  "Away now" to put a wrong state right; later openings flip it from there. API:
  `GET /api/v1/doors/presence[?start&end]`, `POST /api/v1/doors/presence` (create),
  `POST /api/v1/doors/presence/{id}/set`, and `PUT /api/v1/doors/events/{id}`
  (`{"not_leaving": true}`). The logic is in `services/presence.py`.
- Watch the raw messages with `python -m ippolit.collectors.zigbee watch`. Let a new sensor join
  for about 4 minutes with `python -m ippolit.collectors.zigbee pair`, or use "Permit join" on
  http://localhost:8081.

## Google Calendar (read-only, secret iCal address)

ippolit keeps a copy of one Google Calendar so the local assistant can answer "what's on
tomorrow?" and the morning briefing can list the day's appointments. It only reads: nothing
can be added, moved or deleted from here.

Setup: Google Calendar > Settings > the calendar > *Integrate calendar* > *Secret address in iCal
format*. Put it in `~/.config/ippolit/gcal.json` as `{"address": "https://calendar.google.com/..."}`
(mode 600; `.env` points the container at it with `IPPOLIT_CALENDAR_CONFIG_FILE`). Anyone with the
address can read the calendar: it is never logged or returned by the API, and errors name only what
went wrong. If it leaks, reset it in the same place in Google Calendar and put the new one in the file.

- The calendar is fetched at start and every 15 minutes (`IPPOLIT_CALENDAR_INTERVAL_MIN`); the copy is
  kept in `./calendar.ics` (not in git), so the API still answers from the last copy while Google
  cannot be reached. After 90 minutes without a fetch the copy counts as out of date (`stale`).
- Repeating events are expanded; cancelled events and cancelled or moved repetitions are handled.
  Times are local; all-day events have `first_day`/`last_day` (included). Google's video call block
  is removed from descriptions.
- `GET /api/v1/calendar/events?start=&end=&q=` (local days, end included, default today + 6 days,
  at most 400 days; `q` searches title, place and description), `GET /api/v1/calendar/status`,
  `POST /api/v1/calendar/refresh` (fetch now; skipped if the last try was under 30 s ago).
- Try it by hand: `python -m ippolit.collectors.gcal` fetches once and lists the next 7 days.
- The assistant: `tools/ippolit calendar [RANGE] [--find TEXT] [--refresh]`.

## Laundry (Miele 3rd Party API)

`src/ippolit/collectors/miele.py` follows the Miele washer and dryer through the
Miele cloud and records every program run in a separate database `laundry.db`
(not in git). The API has no history of past runs, so only runs while the ippolit
API is running are recorded; it follows the machines live through the event
stream of the Miele API.

- **Setup:** register on [developer.miele.com](https://developer.miele.com/get-involved)
  and save the client ID and secret as `miele_cred.json` (`client_id`,
  `client_secret`; not in git). Then log in once in the browser with the Miele
  account and share the machines: `python -m ippolit.collectors.miele --login`.
  The token is kept in `~/.config/ippolit/miele_token.json` and refreshed by
  itself (in the container: set through `IPPOLIT_MIELE_TOKEN_FILE` in `.env`).
  Access is read only.
- **Runs** (table `laundry_runs`): machine, program, start and end, temperature
  and spin speed (washer) or drying level (dryer), and energy and water if the
  machine reports them. If ippolit was not running when a program ended, the end
  is estimated from the last reported remaining time.
- **State changes** (table `laundry_states`): every change of status, program or
  phase, with everything the machine reported.
- **Daily values** in the main database ("Automatic Values"): `washer_runs`,
  `dryer_runs` (from the first day ippolit watched the machines; runs under
  5 minutes are not counted) and `laundry_energy` (kWh, only on days the machines
  reported their consumption). Runs before 04:00 count for the previous day.
- **Days nobody watched stay empty** (table `laundry_watch`): the collector notes
  how long it was connected on each day, and a day is only written as 0 runs when
  it saw at least 12 hours of it (for the day still running, half of the hours
  since 04:00). Without this a Miele outage wrote a confident "0 runs" for every
  day it covered, which is worse than no value at all.
- **Runs recorded by hand:** Miele only reports the current state, so a run that
  happened while its cloud was unreachable is lost. `POST /api/v1/laundry/runs/manual`
  (`device`, `day`, `count`) adds it as an ordinary run, marked `manual`, without a
  program or energy figure; the daily values then follow from it. `washer_runs` and
  `dryer_runs` are never written directly, because the sync overwrites them.
- **Current state:** `GET /api/v1/laundry/devices` gives each machine's status,
  program, phase, `remaining_minutes` and `received_at` (UTC) of its last report.
  While a program runs (not while paused) `estimated_end` is when it should be
  ready: `received_at` plus the remaining time, as local time with its offset
  (`2026-12-25T16:40:00+01:00`), otherwise `null`. It is counted from the report,
  not from now, and `stale` is `true` when that report is over 5 minutes old (the
  machine stopped answering), so an old estimate is never passed off as fresh.
- **Laundry tab:** current state of both machines (for a running program e.g.
  "Cottons · Spin · ready about 16:40 (in 25 min)"), runs per day or week,
  energy, and a table of all runs.
- **By hand:** `python -m ippolit.collectors.miele` prints what the machines
  report; `--watch` records in the foreground.

### Without the cloud (local network)

`src/ippolit/collectors/miele_local.py` talks to the appliances directly on the
LAN, so a Miele cloud outage does not stop it. They serve their API on port 80
and announce it over mDNS as `_mieleathome._tcp`. Requests are signed
`MieleH256` (HMAC-SHA256 over method, host, path, Accept and Date) with a
64-byte GroupKey, and answers come back AES-CBC encrypted (key: the first half
of the GroupKey, IV: the first half of the signature). Unsigned callers get 404
for every path.

```bash
python -m ippolit.collectors.miele_local probe   --host 192.168.1.167   # changes nothing
python -m ippolit.collectors.miele_local commission --host 192.168.1.167
python -m ippolit.collectors.miele_local devices --host 192.168.1.167
python -m ippolit.collectors.miele_local keys
```

- **Commissioning** needs the appliance in its factory network state. An
  appliance that is already set up answers 403. What worked on the TWH780WP
  (7-segment display), 2026-12-20:
  1. Dial on *MobileStart* (display `Con`), hold ◇ until the countdown ends and
     the display shows `---`: the network setup is reset.
  2. Dial off and back to *MobileStart*: display `APP`, and the appliance opens
     its own WiFi `Miele@home-<type>` for 10 minutes. Its password is the serial
     number from the type plate without the index in front (`40/123456789` →
     `123456789`). It then answers on `http://192.168.1.1`.
  3. From a computer in that WiFi (a phone joined to it with USB tethering works
     as a bridge): `commission --host 192.168.1.1`, then
     `wifi --host 192.168.1.1 --ssid <home WiFi>` (asks for the password, stores
     nothing). `softap` does both in one go. The appliance then joins the home
     WiFi with the keys already in place.

  WPS (hold ◇ until `UPS`) did not work with a Speedport 7.
  `PUT /Security/Commissioning/` carries the header
  `Authorization: MielePairing:Pairing`, which opens the path and skips the
  cloud TAN check. The body is `{"GroupKey": <128 hex>, "GroupID": <16 hex>}`
  — the capital `D` in `GroupID` matters.
- **It replaces the household keys**, so the Miele app has to be paired again.
  Use `--reuse-keys` for the second appliance, so both share one key.
- The keys are generated here, saved to `settings.miele.local_keys_file`
  (`~/.config/ippolit/miele_local.json`, mode 0600) **before** they are sent, so
  an answer that gets lost cannot leave an appliance locked to a key nobody has.
  A malformed key is refused before anything is sent: the appliance does not
  check what it is given and would lock itself out until reset from its panel.
- **Recording.** Every appliance listed in the key file (`appliances`: name →
  host and serial number) is read every 30 seconds by the API
  (`miele.run_local_forever`) and recorded by the same code as cloud reports. A
  machine read locally is taken from there only; what the cloud says about it
  meanwhile is left out. The local API sends codes without texts: texts come
  from what the cloud reported earlier, an unknown code shows as `program 12`.
  It does not report consumption, so `laundry_energy` needs the cloud. If an
  appliance stops answering, its /24 is searched for it every 10 minutes and the
  new address is saved. "No laundry today" (0 runs) is only written when both
  washer and dryer are read locally, or the cloud was watching.
- The protocol is community reverse-engineering, not documented by Miele
  (tiehfood/ha-miele-at-lan, akappner/MieleRESTServer, droman42/asyncmiele), so a
  firmware update can break it.

### Desktop pop-up when a run ends

`scripts/laundry_notify.py` runs on the desktop (not in the container, which gets no
access to the session bus). It asks `GET /api/v1/laundry/runs` every 30 seconds and
calls `notify-send` once for each run that newly ended: title "Dryer finished" (or
"Washer stopped" with the end status, if the program did not run to its end), body
program, duration and end time. The pop-up has normal urgency but never expires, so it
is still there after a minute away. Runs under 5 minutes and runs recorded by hand are
left out. Announced run ids are kept in `~/.local/state/ippolit/laundry-notify.json`;
on the first start nothing that already ended is announced, and after a restart only
runs that ended in the last 3 hours (`--max-age`). Only the standard library is used.

```ini
# ~/.config/systemd/user/laundry-notify.service
[Unit]
Description=Desktop pop-up when the washer or dryer finishes
PartOf=graphical-session.target
After=graphical-session.target

[Service]
ExecStart=/usr/bin/python3 /path/to/ippolit/scripts/laundry_notify.py
Restart=on-failure
RestartSec=30

[Install]
WantedBy=graphical-session.target
```

`systemctl --user enable --now laundry-notify`. The desktop session has to import its
environment into the user manager (`systemctl --user show-environment` must list
`DBUS_SESSION_BUS_ADDRESS` and `WAYLAND_DISPLAY`). `--test` shows one labelled test
pop-up, `--once` checks once, `--api` points to another ippolit.

## Tasks

To-dos in a separate database `tasks.db` (not in git; created at API startup and
included in the database backups). Days are local tracking days (from 04:00, see above).

- **Fields:** title, notes, tags, a planned date (when you want to do it), a due
  date (when it has to be done) and a completion date. A task is done when it has a
  completion date; ticking it off sets today, the edit dialog takes any day.
- **Tags:** household, shopping, implementation, research, communication and
  meeting-prep are created with the database. Typing a new name in a task's tag field, or in the
  Tags box, adds a tag. Deleting a tag removes it from its tasks; the tasks stay.
- **Tasks tab:** new-task form; the list grouped into Overdue, Today (including
  earlier planned tasks not done yet), Tomorrow, This week, Next week, Later, No
  date and Done; a checkbox to tick tasks off and an Edit dialog (with Delete).
  Filters: open/done/all, text, tags (any or all of them, or without a tag), and a
  period (overdue, today, this week, next 7 days, this month, last 7/30 days,
  custom) applied to the planned, due or completion date, or planned or due.
  Clicking a tag shows only its tasks.
- **Routine tasks:** chores listed in `.env` as `IPPOLIT_TRACKING_ROUTINES`, e.g.
  `[{"counter": "plants", "title": "Water plants", "every": "daily"}, {"counter": "bins",
  "title": "Bins out", "every": "monday"}]` (`every`: `daily` or a weekday; none by default).
  Each is added to the list on its day (tag `routine`) and has a yes/no counter of the same
  name in the main database (created if missing; an existing one keeps its history). Ticking it writes yes on the day it was done; when the next one comes (a day
  starts at 04:00) an undone one is deleted and its day gets no. Done routine tasks never
  show on the website, and their counters are only shown (read-only) in the daily view; an
  NFC tag (`/quick/<counter>`) ticks the open task.
- **API:** `GET /api/v1/tasks/` (filters `status`, `tag` (repeat), `tag_mode`,
  `untagged`, `date_field`, `start`, `end`, `without_date`, `overdue`, `q`, `sort`,
  `hide_done_routines`),
  `POST /api/v1/tasks/`, `GET|PATCH|DELETE /api/v1/tasks/{id}`,
  `POST /api/v1/tasks/{id}/complete` (optional `{"completed_date": ...}`),
  `POST /api/v1/tasks/{id}/reopen`, `GET|POST /api/v1/tasks/tags`,
  `DELETE /api/v1/tasks/tags/{name}`
- **Tests:** `.venv/bin/python -m unittest discover -s tests` (runs the API with
  all databases in a temporary folder)

## Food

What was eaten, in a separate database `food.db` (not in git; created at API startup
and included in the database backups). Like a weighing, something eaten before 04:00
counts for the previous day.

- **Foods:** a list of foods with what is in them and how they are cooked, the
  products/manufacturers, a unit (portion, drink, ...) and optionally kcal and protein
  per unit. Foods are added or edited in the tab; they are not deleted (hide them).
- **Meals and parts:** a meal is made of other foods of the list (its parts), and each
  part can also be logged alone. Created with the database: the two chickpea-tofu meals
  (= Chickpea tofu (oven) + 2 x Carrots (oven) + Couscous / + 2 x Potatoes (air fryer);
  carrots and potatoes are counted per piece) and the
  two Huel Black drinks; an older food.db gets the parts once at startup (the earlier
  single part "Chickpea tofu & carrots (oven)" is split into tofu and carrots). A meal without own
  kcal/protein adds up its parts (when all are known). Filtering by a part also finds the
  meals with it. In the weekday card a meal is done when logged whole or all its parts
  alone; "partly" offers to log the rest.
- **Entries:** a food of the list or free text, an amount (in the food's unit), the day,
  the time (HH:MM, optional) and notes. kcal/protein of an entry = amount x the food's
  values, when known.
- **Caffeine:** a food can have caffeine (mg per unit; the Caffè Latte has 95 mg, set once
  when the column is added). Logging it appends amount x mg to the day's `caffeine` values
  in the main database, and the entry remembers how much (`caffeine_mg`). Changing the
  entry's amount, day or food, or deleting it, takes one value of that size out of that
  day again (no error if it was removed by hand already). Don't also tap/log caffeine for it.
- **Drinks (litres per day):** a food can have a volume (`fluid_ml` per unit) and be marked
  plain water. From the logged entries two daily values are written to the main database, so
  the Charts tab can plot them: `water_litres` (plain water) and `fluid_litres` (every drink
  with a volume, water included). "Water refill" is 690 ml (one refill of the flask, measured;
  the entry stands for the flask that was just emptied), "Mio Mio Mate Zero" 500 ml (both set
  once at startup when the columns are new). The two Huel Black drinks count 440 ml per
  500 ml bottle (estimated water content, about 87 %; set by hand on 2026-12-20). The values are recomputed after every change of an
  entry or a food. Missing is not 0: days before the first logged water have no values, days
  without a drink entry have none, and `water_litres` is empty on a day with other drinks only.
- **Food tab:** on weekdays a "Usual weekday" card for the day in the form suggests
  Caffè Latte -> couscous meal -> potato meal (`WEEKDAY_PLAN` in
  `services/food_service.py`, also used by the assistant); nothing is stored until one is tapped or "Log all". One-tap buttons log one portion
  now (with Undo); the form takes free text, amount, day and time. Entries are listed by
  day (kcal total where known) with filters (period, food, free-text only, search) and
  an Edit dialog (with Delete).
- **API:** `GET|POST /api/v1/food/items` (`include_inactive`),
  `PATCH /api/v1/food/items/{id}` (`part_ids` makes it a meal, `part_amounts` = units of a
  part in one meal; logging a part from a meal uses that amount), `GET /api/v1/food/plan?day=` (the usual weekday and
  what of it is logged), `GET /api/v1/food/entries` (`start`, `end`,
  `item_id` (repeat), `include_meals`, `free_text_only`, `q`, `limit`), `POST /api/v1/food/entries`
  (`item_id` or `free_text`; without `day` it is now), `GET|PATCH|DELETE
  /api/v1/food/entries/{id}`

## Caffeine in the blood

The Timeseries tab models the caffeine level over time from the food diary: every food entry with
caffeine (the Huel latte 95 mg, Mio Mio Mate 100 mg) is one dose at its logged time. It is a
one-compartment model with first-order absorption and elimination, the usual description of
caffeine in the pharmacokinetic literature:

    C(t) = D / V * ka / (ka - ke) * (exp(-ke t) - exp(-ka t))

and the doses add up. The volume of distribution V is 0.7 l per kg of the last logged weight, the
absorption rate ka is 5 / h (peak after 30-60 min), and the half-life can be set in the tab
(4.5 h by default; between people it ranges from about 1.5 to 9.5 h, which makes it the parameter
worth fitting). The night hours are shaded so the level at bedtime can be read off.

Only the food diary is used, because that is where a dose has a clock time. The values of the
`caffeine` variable carry no time, so the older history is deliberately left out, and a caffeine
food logged without a time is counted under the chart instead of being given a guessed time.

The API is `GET /api/v1/caffeine/curve?start=&end=&step_min=&half_life_h=` for the curve with its
doses, and `GET /api/v1/caffeine/level?at=` for a single moment, for instance at bedtime.

## Symptoms

Health notes in a separate database `symptoms.db` (not in git; created at API startup and
included in the database backups). Days are calendar days (no 04:00 shift).

- **Entries:** a symptom name (free text; a name already used keeps its spelling), the start
  day and time, the end day and time (empty = still going on; an end time before the start
  time ends the next day), a severity 1-10 (optional) and notes. The duration is shown when
  both times are known.
- **Symptoms tab:** a form with buttons for the most used names; the list (period, symptom,
  search) shows ongoing symptoms on top with "Ended now", then the others by day; an Edit
  dialog (with Delete).
- **API:** `GET /api/v1/symptoms/names`, `GET /api/v1/symptoms/entries` (`start`, `end`:
  entries that overlap them; `name`, `q`, `ongoing_only`, `limit`), `POST
  /api/v1/symptoms/entries` (without `day` it starts now), `GET|PATCH|DELETE
  /api/v1/symptoms/entries/{id}`

## TRMNL X Screen

`src/ippolit/trmnl/` makes the ippolit API the server of a TRMNL X e-ink
display ("bring your own server"), so the device gets its image directly from
this PC and nothing goes through trmnl.com. The screen shows the current outside
and inside temperature, the inside CO2, a plot of the weight of the last
7 finished days and, next to it, the hand wash count (`hw`) and caffeine total (sum
of the caffeine values; see `COUNTERS` in `screen.py`) of the day still going on: until
04:00 that is the day before. It is drawn as a 1872x1404 PNG with 16 grays.

- **Setup:** in the device's WiFi setup page (captive portal), set the custom
  server / API URL to `http://<IP of this PC>:8008` (e.g. `http://192.168.1.135:8008`).
  The device then calls `GET /api/setup` once and `GET /api/display` on every
  wake-up.
- **Updates:** the device wakes every 15 minutes (`IPPOLIT_TRMNL_REFRESH_RATE`,
  seconds). Each wake-up starts a Google Health sync, waits up to 10 seconds for
  it and then renders the screen. While the PC is off, the device cannot reach
  the server and keeps retrying.
- **Old values:** an air value older than 10 minutes is shown grey with its
  time, and "no data" if there is none in the last 6 hours.
- **Preview:** http://localhost:8008/trmnl/preview.png shows the current screen.

## Configuration

Set environment variables to customize behavior:

```bash
# Database
export IPPOLIT_DB_URL="sqlite:///./my_data.db"
export IPPOLIT_DB_ECHO="false"

# API Server
export IPPOLIT_API_HOST="0.0.0.0"
export IPPOLIT_API_PORT="8080"
export IPPOLIT_API_DEBUG="false"

# Application
export IPPOLIT_DATA_DIR="/path/to/data"
export IPPOLIT_LOG_LEVEL="INFO"

# Timeseries / AirGradient (can also go into .env)
export IPPOLIT_TS_URL="sqlite:///./timeseries.db"
export IPPOLIT_TS_POLL_INTERVAL="2"
export IPPOLIT_TS_AIRGRADIENT_TOKEN="..."
export IPPOLIT_TS_BACKFILL_INITIAL_DAYS="10"

# Google Health sync
export IPPOLIT_GOOGLE_CONFIG_DIR="$HOME/.config/ippolit"
export IPPOLIT_GOOGLE_SYNC_DAYS="14"
export IPPOLIT_GOOGLE_HEART_RATE_INITIAL_DAYS="30"

# Car
export IPPOLIT_PLEOS_CREDENTIALS_FILE="pleos_cred.json"
export IPPOLIT_PLEOS_POLL_INTERVAL="3600"

# Laundry (Miele)
export IPPOLIT_MIELE_CREDENTIALS_FILE="miele_cred.json"
export IPPOLIT_MIELE_TOKEN_FILE="$HOME/.config/ippolit/miele_token.json"
export IPPOLIT_MIELE_LANGUAGE="en"

# Tasks
export IPPOLIT_TASKS_URL="sqlite:///./tasks.db"

# Hour at which a tracking day starts (before it, it is still the day before)
export IPPOLIT_TRACKING_DAY_START_HOUR="4"

# Food
export IPPOLIT_FOOD_URL="sqlite:///./food.db"

# Website: the API the Shiny app talks to
export IPPOLIT_API_URL="http://localhost:8008/api/v1"

# TRMNL X screen
export IPPOLIT_TRMNL_REFRESH_RATE="900"
export IPPOLIT_TRMNL_WEIGHT_DAYS="7"
```

## Development

### Running Tests

```bash
# Install dev dependencies
uv pip install -e .[dev]

# Run tests
pytest

# Run with coverage
pytest --cov=src/ippolit
```

### Database Migrations

```bash
# Create new migration
alembic revision --autogenerate -m "Description"

# Apply migrations
alembic upgrade head

# Rollback migration  
alembic downgrade -1
```

### Code Quality

```bash
# Format code
black src/ tests/

# Lint code
ruff src/ tests/

# Type checking
mypy src/
```

## License

MIT License - see LICENSE file for details.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Run the test suite
6. Submit a pull request