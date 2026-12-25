"""
Daily Data Tracker - Python Shiny App

A web interface for tracking and editing daily personal data.

Setup:
- For Ultrahuman integration, create a keys.json file with your API key
- Example: echo "Bearer your_ultrahuman_api_key_here" > keys.json

Ultrahuman Metrics Imported:
- sleep_hours: Total sleep time including awake periods
- sleep_hours_actual: Actual sleep time excluding awake periods
- sleep_phase_deep: Deep sleep duration
- sleep_phase_light: Light sleep duration  
- sleep_phase_rem: REM sleep duration
- vo2_max: VO2 Max fitness measurement
- temperature: Average body temperature
"""

import asyncio
import os
import re
import requests

from ippolit.config import settings
from ippolit.day import DAY_START, current_day, day_of
#from google_auth_oauthlib.flow import InstalledAppFlow # TODO: Add google health support
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Any, Tuple
import json
from pathlib import Path

from shiny import App, ui, render, reactive, Inputs, Outputs, Session
from shiny.types import ImgData
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from shinywidgets import output_widget, render_widget




# API Configuration
API_BASE_URL = os.environ.get("IPPOLIT_API_URL", "http://localhost:8008/api/v1")

# Data types filled by scripts (process_receipts.py) that are not shown on the website
HIDDEN_DATA_TYPES = {"price"}
# Not in the daily view because a tab of their own shows them (still in the Charts tab)
# Data types that have a tab of their own: shown there and nowhere else, so the daily view
# does not repeat them in its "Automatic Values" box.
OWN_TAB_DATA_TYPES = {
    "car_distance", "car_battery", "car_charged",                    # Car tab
    "washer_runs", "dryer_runs", "laundry_energy",                   # Laundry tab
    "print_jobs", "print_hours", "print_filament",                   # 3D printer tab
    "vacuum_runs", "vacuum_minutes", "vacuum_area",                  # Vacuum tab
    "kovaaks_runs",                                                  # KovaaK's tab
    "sleep_hours", "sleep_hours_actual", "sleep_phase_deep",         # Sleep tab
    "sleep_phase_light", "sleep_phase_rem", "sleep_start", "sleep_end",
}

# Data types filled automatically by Ultrahuman, the Google Health sync
# (ippolit.collectors.google_health), the KovaaK's import and the car
# (ippolit.collectors.pleos) and the laundry (ippolit.collectors.miele): shown read-only in the "Automatic Values"
# box of the daily view and never saved from the form
AUTOMATIC_METRICS = {
    "vo2_max", "temperature",
    "weight", "steps", "resting_heart_rate",
    "sleep_hours", "sleep_hours_actual", "sleep_phase_deep", "sleep_phase_light", "sleep_phase_rem",
    "sleep_start", "sleep_end",
    "kovaaks_runs",
    "car_distance", "car_battery", "car_charged",
    "washer_runs", "dryer_runs", "laundry_energy",
    "print_jobs", "print_hours", "print_filament",
    "vacuum_runs", "vacuum_minutes", "vacuum_area",
    "water_litres", "fluid_litres",  # from the drinks logged in the Food tab
}
# The yes/no counters of the routine tasks (IPPOLIT_TRACKING_ROUTINES) are set by ticking the task in the
# Tasks tab (or by an NFC tag), never in the daily form: shown read-only with the automatic values
AUTOMATIC_METRICS |= {r["counter"] for r in settings.tracking.routines}
# Yes/no values no longer asked in the daily form and never saved from it; their history stays in the database
RETIRED_FORM_METRICS = {"exercise"}
# Automatic values shown as a clock time (hours after midnight, 24.5 = 00:30)
CLOCK_METRICS = {"sleep_start", "sleep_end"}
# Automatic values shown without decimals
WHOLE_METRICS = {"steps", "resting_heart_rate", "kovaaks_runs", "car_battery", "washer_runs", "dryer_runs", "print_jobs", "vacuum_runs", "vacuum_minutes", "vacuum_area"}

# --- Sleep tab ---------------------------------------------------------------------------------
# The night's values, all from the Google Health sync. sleep_start and sleep_end are hours after
# midnight, so 24.5 means 00:30 and 22.0 means 22:00 the evening before.
SLEEP_TOTAL = "sleep_hours"
SLEEP_ACTUAL = "sleep_hours_actual"
SLEEP_PHASES = {
    "sleep_phase_deep": ("Deep", "#1f4e79"),
    "sleep_phase_light": ("Light", "#6fa8dc"),
    "sleep_phase_rem": ("REM", "#9b7fd4"),
}
SLEEP_CLOCK = {"sleep_start": ("Bedtime", "#c0784a"), "sleep_end": ("Wake-up", "#4a9c7d")}
SLEEP_METRICS = [SLEEP_TOTAL, SLEEP_ACTUAL, *SLEEP_PHASES, *SLEEP_CLOCK]
SLEEP_TOTAL_COLOR = "#333333"
SLEEP_ACTUAL_COLOR = "#888888"

# Data types written by the AirGradient collector (daily averages of the timeseries):
# not shown in the daily view, only available in the Charts tab
CHART_ONLY_SUFFIX = "_daily_avg"

# Air quality chart: averaging buckets in seconds (0 = full resolution), subplot titles, colors
AIR_BUCKETS = [0, 10, 30, 60, 300, 900, 3600, 10800]
AIR_UNIT_TITLES = {"ppm": "CO2", "µg/m³": "PM2.5", "°C": "Temperature", "%": "Relative humidity", "bpm": "Heart rate"}
# Timeseries that are not about air (chart title: "Air quality" only when none of these is plotted)
AIR_NOT_AIR = {"heart_rate"}
AIR_COLORS = {"inside": "steelblue", "outside": "darkorange", "heart_rate": "crimson"}
# Door sensors in the timeseries chart: one colour per door, open periods shaded in it
DOOR_COLORS = ["#2ca02c", "#9467bd", "#17becf", "#bcbd22"]
PRESENCE_COLOR = "#ff7f0e"  # presence signals in the Doors tab: shaded while indoors

# KovaaK's tab: stats files sent to the API per request, and one color per selected
# scenario (categorical palette in fixed order, so at most this many scenarios at once)
KOVAAKS_BATCH = 200
KOVAAKS_COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
# Showing all challenges of a type: the most played get the colors, the others this gray
KOVAAKS_OTHER_COLOR = "#898781"

# Laundry tab: one fixed color per machine
LAUNDRY_COLORS = {"washer": "#2a78d6", "dryer": "#eb6834"}
LAUNDRY_NAMES = {"washer": "Washer", "dryer": "Dryer"}
# Runs that start before 04:00 count for the previous day (like the daily values)
LAUNDRY_DAY_START = DAY_START
# Shorter runs (started by mistake and cancelled) are listed but not counted, like in washer_runs
LAUNDRY_MIN_RUN_MINUTES = 5
# 3D printer tab: colours of a job by how it ended; jobs shorter than this are listed but not counted
PRINTER_COLORS = {"finished": "#2a9d5c", "printing": "#2a78d6", "other": "#eb6834"}
PRINTER_RESULT_NAMES = {"finished": "Finished", "printing": "Printing", "other": "Failed, cancelled or not seen"}
PRINTER_MIN_JOB_MINUTES = 2
VACUUM_COLOR = "#7a5cc7"
# Groups of the challenge selection, by the type the API detects
KOVAAKS_KINDS = {"tracking": "Tracking", "flick": "Flick"}
# Above this many tries, the lines are drawn without a marker per try
KOVAAKS_MARKER_LIMIT = 150
# Viscose tab: one color per category of the benchmark in the grid of all scenarios
VISCOSE_CATEGORY_COLORS = {
    "Control Tracking": "#2a78d6", "Reactive Tracking": "#1baf7a",
    "Flick Tech": "#eb6834", "Click Timing": "#6250d6",
}
VISCOSE_GRID_COLUMNS = 3
VISCOSE_RADAR_COLOR = "#2a78d6"


class DataAPI:
    """Client for interacting with the Ippolit API."""
    
    def __init__(self, base_url: str = API_BASE_URL):
        self.base_url = base_url.rstrip("/")
    
    def get_data_types(self) -> List[Dict[str, Any]]:
        """Get all available data types."""
        try:
            url = f"{self.base_url}/data-types/"
            response = requests.get(url)
            response.raise_for_status()
            data = response.json()
            # API returns {"data_types": [...]}
            result = data.get("data_types", [])
            return result
        except Exception as e:
            print(f"Error getting data types: {e}")
            return []
    
    def get_daily_summary(self, target_date: date) -> Dict[str, Any]:
        """Get daily summary for a specific date."""
        try:
            url = f"{self.base_url}/daily/{target_date.isoformat()}/summary"
            response = requests.get(url)
            response.raise_for_status()
            data = response.json()
            return data
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                return {"date": target_date.isoformat(), "scalars": {}, "arrays": {}, "tasks": {}}
            print(f"Error getting daily summary: {e}")
            return {"date": target_date.isoformat(), "scalars": {}, "arrays": {}, "tasks": {}}
        except Exception as e:
            print(f"Error getting daily summary: {e}")
            return {"date": target_date.isoformat(), "scalars": {}, "arrays": {}, "tasks": {}}
    
    def update_scalar_entry(self, data_type_id: int, entry_date: date, value: Optional[float]) -> bool:
        """Update or create a scalar entry."""
        try:
            response = requests.post(
                f"{self.base_url}/entries/scalar/{data_type_id}/{entry_date.isoformat()}",
                json={"value": value}
            )
            response.raise_for_status()
            return True
        except Exception as e:
            print(f"Error updating scalar entry: {e}")
            return False
    
    def update_array_entry(self, data_type_id: int, entry_date: date, values: List[float]) -> bool:
        """Update or create an array entry."""
        try:
            response = requests.post(
                f"{self.base_url}/entries/array/{data_type_id}/{entry_date.isoformat()}",
                json={"values": values}
            )
            response.raise_for_status()
            return True
        except Exception as e:
            print(f"Error updating array entry: {e}")
            return False
    
    def update_task_entry(self, data_type_id: int, entry_date: date, completed: bool) -> bool:
        """Update or create a task entry."""
        try:
            response = requests.post(
                f"{self.base_url}/entries/task/{data_type_id}/{entry_date.isoformat()}",
                json={"completed": completed}
            )
            response.raise_for_status()
            return True
        except Exception as e:
            print(f"Error updating task entry: {e}")
            return False

    def delete_day_entries(self, data_types: List[Dict[str, Any]], entry_date: date) -> tuple[int, int]:
        """Delete all entries for a given date across all data types.

        Returns:
            Tuple of (deleted_count, error_count).
        """
        deleted = 0
        errors = 0
        kind_to_path = {"scalar": "scalar", "array": "array", "boolean": "task"}
        for dt in data_types:
            data_type_id = dt.get("id")
            kind = dt.get("data_kind")
            path = kind_to_path.get(kind)
            if not data_type_id or not path:
                continue
            try:
                response = requests.delete(
                    f"{self.base_url}/entries/{path}/{data_type_id}/{entry_date.isoformat()}"
                )
                if response.status_code in (200, 204):
                    deleted += 1
                elif response.status_code != 404:
                    errors += 1
            except Exception as e:
                print(f"Error deleting {dt.get('name')} for {entry_date}: {e}")
                errors += 1
        return deleted, errors

    def get_scalar_entries_range(self, data_type_id: int, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """Get all scalar entries for a data type within a date range."""
        try:
            response = requests.get(
                f"{self.base_url}/entries/scalar/{data_type_id}/range",
                params={"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
            )
            response.raise_for_status()
            return response.json().get("entries", [])
        except Exception as e:
            print(f"Error getting scalar range: {e}")
            return []

    def get_array_entries_range(self, data_type_id: int, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """Get all array entries for a data type within a date range."""
        try:
            response = requests.get(
                f"{self.base_url}/entries/array/{data_type_id}/range",
                params={"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
            )
            response.raise_for_status()
            return response.json().get("entries", [])
        except Exception as e:
            print(f"Error getting array range: {e}")
            return []

    def get_task_entries_range(self, data_type_id: int, start_date: date, end_date: date) -> List[Dict[str, Any]]:
        """Get all task entries for a data type within a date range."""
        try:
            response = requests.get(
                f"{self.base_url}/entries/task/{data_type_id}/range",
                params={"start_date": start_date.isoformat(), "end_date": end_date.isoformat()}
            )
            response.raise_for_status()
            return response.json().get("entries", [])
        except Exception as e:
            print(f"Error getting task range: {e}")
            return []

    def get_timeseries(self) -> List[Dict[str, Any]]:
        """Get all timeseries definitions."""
        try:
            response = requests.get(f"{self.base_url}/timeseries/")
            response.raise_for_status()
            return response.json().get("timeseries", [])
        except Exception as e:
            print(f"Error getting timeseries: {e}")
            return []

    def get_timeseries_points(self, name: str, start: datetime, end: datetime, bucket: int) -> Optional[Dict[str, Any]]:
        """Get the points of a timeseries, averaged into buckets of `bucket` seconds (0 = full resolution)."""
        try:
            response = requests.get(
                f"{self.base_url}/timeseries/{name}/points",
                params={"start": start.isoformat(), "end": end.isoformat(), "bucket": bucket}
            )
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting timeseries points for {name}: {e}")
            return None

    def get_door_status(self) -> Optional[Dict[str, Any]]:
        """Door sensors and their last report; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/doors/status")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting door status: {e}")
            return None

    def get_door_events(self, start: Optional[datetime], end: datetime, sensor_id: Optional[int] = None,
                        limit: Optional[int] = None) -> Optional[List[Dict[str, Any]]]:
        """Openings and closings between start (None: from the first) and end (aware datetimes),
        newest first."""
        try:
            params = {"start": start.isoformat() if start else None, "end": end.isoformat(), "days": 0,
                      "sensor_id": sensor_id, "limit": limit}
            response = requests.get(f"{self.base_url}/doors/events",
                                    params={k: v for k, v in params.items() if v is not None})
            response.raise_for_status()
            return response.json()["events"]
        except Exception as e:
            print(f"Error getting door events: {e}")
            return None

    def get_presence(self, start: Optional[datetime] = None, end: Optional[datetime] = None) -> Optional[List[Dict[str, Any]]]:
        """Presence signals (e.g. "Manuel indoors"); with start/end also their changes in that range."""
        try:
            params = {k: v.isoformat() for k, v in (("start", start), ("end", end)) if v is not None}
            response = requests.get(f"{self.base_url}/doors/presence", params=params)
            response.raise_for_status()
            return response.json()["signals"]
        except Exception as e:
            print(f"Error getting presence: {e}")
            return None

    def door_request(self, method: str, path: str, body: Dict[str, Any]) -> tuple:
        """PUT/POST below /doors; (ok, result or error text)."""
        try:
            response = requests.request(method, f"{self.base_url}/doors/{path}", json=body, timeout=10)
            if response.status_code >= 400:
                try:
                    return False, str(response.json().get("detail", response.text))
                except ValueError:
                    return False, response.text
            return True, response.json()
        except Exception as e:
            print(f"Error in door request {method} {path}: {e}")
            return False, "API not reachable"

    def get_kovaaks_files(self) -> Optional[set]:
        """File names of all imported KovaaK's runs, None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/files")
            response.raise_for_status()
            return set(response.json().get("files", []))
        except Exception as e:
            print(f"Error getting KovaaK's files: {e}")
            return None

    def upload_kovaaks_runs(self, files: List[tuple]) -> Optional[Dict[str, Any]]:
        """Upload stats files as (file name, content) pairs."""
        try:
            response = requests.post(
                f"{self.base_url}/kovaaks/runs",
                files=[("files", (name, content, "text/csv")) for name, content in files],
            )
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error uploading KovaaK's runs: {e}")
            return None

    def get_kovaaks_scenarios(self) -> List[Dict[str, Any]]:
        """All KovaaK's scenarios, most recently played first."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/scenarios")
            response.raise_for_status()
            return response.json().get("scenarios", [])
        except Exception as e:
            print(f"Error getting KovaaK's scenarios: {e}")
            return []

    def get_kovaaks_benchmark(self) -> List[Dict[str, Any]]:
        """The scenarios of the Viscose benchmark in its order, with the runs summarized."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/benchmark")
            response.raise_for_status()
            return response.json().get("scenarios", [])
        except Exception as e:
            print(f"Error getting the KovaaK's benchmark: {e}")
            return []

    def get_kovaaks_benchmark_days(self) -> List[Dict[str, Any]]:
        """Per day the average of all runs of the benchmark's scenarios (in % of the best)."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/benchmark/days")
            response.raise_for_status()
            return response.json().get("days", [])
        except Exception as e:
            print(f"Error getting the KovaaK's benchmark days: {e}")
            return []

    def get_kovaaks_runs(self, scenario: str) -> Optional[Dict[str, Any]]:
        """The runs of a KovaaK's scenario in the order played."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/runs", params={"scenario": scenario})
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting KovaaK's runs of {scenario}: {e}")
            return None

    def get_kovaaks_daily(self, scenario: str) -> List[Dict[str, Any]]:
        """Per day the middle of the first three runs of a scenario (complete=False: fewer runs)."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/daily", params={"scenario": scenario}, timeout=15)
            response.raise_for_status()
            return response.json()["days"]
        except Exception as e:
            print(f"Error getting KovaaK's days of {scenario}: {e}")
            return []

    def get_kovaaks_goals(self, active: bool = False) -> Optional[List[Dict[str, Any]]]:
        """Coaching goals with their status; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/goals", params={"active": str(active).lower()}, timeout=15)
            response.raise_for_status()
            return response.json()["goals"]
        except Exception as e:
            print(f"Error getting KovaaK's goals: {e}")
            return None

    def get_kovaaks_practice(self, weeks: int = 8) -> Optional[Dict[str, Any]]:
        """Minutes played per week against the weekly budget."""
        try:
            response = requests.get(f"{self.base_url}/kovaaks/practice", params={"weeks": weeks}, timeout=15)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting KovaaK's practice time: {e}")
            return None

    def kovaaks_goal_request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> tuple:
        """A change to the goals; returns (ok, the response JSON or an error text)."""
        try:
            response = requests.request(method, f"{self.base_url}/kovaaks/goals{path}", json=body, timeout=15)
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                if isinstance(detail, list):
                    detail = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)
                return False, str(detail)
            return True, response.json() if response.content else None
        except Exception as e:
            print(f"Error in goal request {method} {path}: {e}")
            return False, "API not reachable"

    def get_laundry_runs(self, days: int = 0) -> Optional[List[Dict[str, Any]]]:
        """Recorded washer and dryer runs, newest first; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/laundry/runs", params={"days": days})
            response.raise_for_status()
            return response.json().get("runs", [])
        except Exception as e:
            print(f"Error getting laundry runs: {e}")
            return None

    def get_print_jobs(self, days: int = 0) -> Optional[List[Dict[str, Any]]]:
        """Recorded jobs of the 3D printer, newest first; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/printer/jobs", params={"days": days})
            response.raise_for_status()
            return response.json()["jobs"]
        except requests.RequestException as e:
            print(f"Error getting print jobs: {e}")
            return None

    def get_printer_status(self) -> Optional[Dict[str, Any]]:
        """Current state of the 3D printer."""
        try:
            response = requests.get(f"{self.base_url}/printer/status")
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            print(f"Error getting printer status: {e}")
            return None

    def get_vacuum_runs(self, days: int = 0) -> Optional[List[Dict[str, Any]]]:
        """Recorded cleaning runs of the robot vacuum, newest first; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/vacuum/runs", params={"days": days})
            response.raise_for_status()
            return response.json()["runs"]
        except requests.RequestException as e:
            print(f"Error getting vacuum runs: {e}")
            return None

    def get_vacuum_status(self) -> Optional[Dict[str, Any]]:
        """Current state of the robot vacuum."""
        try:
            response = requests.get(f"{self.base_url}/vacuum/status")
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            print(f"Error getting vacuum status: {e}")
            return None

    def get_notes(self, days: int = 0, q: str = "") -> Optional[List[Dict[str, Any]]]:
        """Dictated notes with their texts, newest first; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/notes", params={"days": days, "q": q, "full": "true"})
            response.raise_for_status()
            return response.json()["notes"]
        except requests.RequestException as e:
            print(f"Error getting notes: {e}")
            return None

    def note_request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                     timeout: float = 30) -> tuple:
        """A change to the notes; returns (ok, the response JSON or an error text). A merge waits
        for the local language model, so it is given a long timeout."""
        try:
            response = requests.request(method, f"{self.base_url}/notes{path}", json=body, timeout=timeout)
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                if isinstance(detail, list):  # validation errors
                    detail = "; ".join(str(d.get("msg")) for d in detail)
                return False, str(detail)
            return True, response.json() if response.content else None
        except requests.Timeout:
            return False, "the language model took too long"
        except Exception as e:
            print(f"Error in note request {method} {path}: {e}")
            return False, "API not reachable"

    def upload_note_audio(self, path: str, filename: str, content_type: Optional[str], name: Optional[str],
                          recorded_at: Optional[str]) -> tuple:
        """A voice recording for the dictate tool on the PC; returns (ok, the response JSON or an error text)."""
        try:
            with open(path, "rb") as f:
                response = requests.post(
                    f"{self.base_url}/notes/audio",
                    files={"file": (filename, f, content_type or "application/octet-stream")},
                    data={k: v for k, v in {"name": name, "recorded_at": recorded_at}.items() if v},
                    timeout=300,
                )
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                return False, str(detail)
            return True, response.json()
        except Exception as e:
            print(f"Error uploading a voice note: {e}")
            return False, "API not reachable"

    def get_note_inbox(self) -> Optional[Dict[str, Any]]:
        """Uploaded recordings dictate has not finished yet (pending) or could not use (failed)."""
        try:
            response = requests.get(f"{self.base_url}/notes/inbox", timeout=10)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            print(f"Error getting the voice inbox: {e}")
            return None

    def get_laundry_devices(self) -> Optional[Dict[str, Any]]:
        """Current state of washer and dryer."""
        try:
            response = requests.get(f"{self.base_url}/laundry/devices")
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting laundry devices: {e}")
            return None

    # Tasks

    def get_tasks(self, **params: Any) -> Optional[Dict[str, Any]]:
        """Tasks matching the filters (see GET /tasks/); None if the API is not reachable, or
        {"error": text} if it refused the filter."""
        try:
            response = requests.get(f"{self.base_url}/tasks/", params={k: v for k, v in params.items() if v not in (None, "", [])})
            if response.status_code in (400, 404, 422):
                return {"error": response.json().get("detail", response.text)}
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting tasks: {e}")
            return None

    def get_task_tags(self) -> Optional[List[Dict[str, Any]]]:
        """All tags with their task counts; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/tasks/tags")
            response.raise_for_status()
            return response.json().get("tags", [])
        except Exception as e:
            print(f"Error getting task tags: {e}")
            return None

    def task_request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> tuple:
        """A change to the tasks; returns (ok, the response JSON or an error text)."""
        try:
            response = requests.request(method, f"{self.base_url}/tasks{path}", json=body)
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                if isinstance(detail, list):  # validation errors
                    detail = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)
                return False, str(detail)
            return True, response.json() if response.content else None
        except Exception as e:
            print(f"Error in task request {method} {path}: {e}")
            return False, "API not reachable"

    # Food

    def caffeine_curve(self, start: date, end: date, half_life_h: float,
                       step_min: int = 10) -> Optional[Dict[str, Any]]:
        """The modelled caffeine level in the blood over those days."""
        try:
            response = requests.get(f"{self.base_url}/caffeine/curve", params={
                "start": start.isoformat(), "end": end.isoformat(),
                "step_min": step_min, "half_life_h": half_life_h})
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting caffeine curve: {e}")
            return None

    def food_request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                     params: Optional[Dict[str, Any]] = None) -> tuple:
        """A request to /food; returns (ok, the response JSON or an error text)."""
        try:
            response = requests.request(method, f"{self.base_url}/food{path}", json=body,
                                        params={k: v for k, v in (params or {}).items() if v not in (None, "", [])})
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                if isinstance(detail, list):  # validation errors
                    detail = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)
                return False, str(detail)
            return True, response.json() if response.content else None
        except Exception as e:
            print(f"Error in food request {method} {path}: {e}")
            return False, "API not reachable"

    # Symptoms

    def symptoms_request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
                         params: Optional[Dict[str, Any]] = None) -> tuple:
        """A request to /symptoms; returns (ok, the response JSON or an error text)."""
        try:
            response = requests.request(method, f"{self.base_url}/symptoms{path}", json=body,
                                        params={k: v for k, v in (params or {}).items() if v not in (None, "", [])})
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                if isinstance(detail, list):  # validation errors
                    detail = "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])}: {d.get('msg')}" for d in detail)
                return False, str(detail)
            return True, response.json() if response.content else None
        except Exception as e:
            print(f"Error in symptoms request {method} {path}: {e}")
            return False, "API not reachable"

    # Car

    def get_car(self, path: str, **params: Any) -> Optional[Dict[str, Any]]:
        """GET /car/<path>; None if the API is not reachable."""
        try:
            response = requests.get(f"{self.base_url}/car/{path}", params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            print(f"Error getting car {path}: {e}")
            return None


# Initialize API client
api = DataAPI()


def insert_gaps(times: List[datetime], values: List[float], factor: float = 2.5, neighbors: int = 5) -> tuple:
    """Insert None (a break in the plotted line) where data is actually missing.

    The spacing of the data changes (2 s live, 1 min cloud raw, 5/60 min cloud
    averages, or the chart's averaging bucket), so a step counts as a gap when it
    is more than `factor` times the median step of the `neighbors` steps before
    and after it.
    """
    steps = [(b - a).total_seconds() for a, b in zip(times, times[1:])]
    xs, ys = list(times[:1]), list(values[:1])
    for i, step in enumerate(steps):
        nearby = sorted(steps[max(0, i - neighbors):i] + steps[i + 1:i + 1 + neighbors])
        if nearby and step > factor * nearby[len(nearby) // 2]:
            xs.append(None)
            ys.append(None)
        xs.append(times[i + 1])
        ys.append(values[i + 1])
    return xs, ys


def door_periods(start: datetime, end: datetime) -> Tuple[Dict[str, List[Tuple[datetime, datetime]]],
                                                         Dict[str, List[Tuple[datetime, bool]]]]:
    """For each door: its open periods and its changes between start and end (aware UTC), as
    naive local times. Whether a door was open at the start is its last change before the start
    (closed if there is none)."""
    status = api.get_door_status() or {}
    events = api.get_door_events(start, end)
    if not events and not status.get("sensors"):
        return {}, {}
    lo, hi = _local(start.astimezone(timezone.utc).replace(tzinfo=None).isoformat()), \
        _local(end.astimezone(timezone.utc).replace(tzinfo=None).isoformat())
    changes: Dict[str, List[Tuple[datetime, bool]]] = {}
    for event in reversed(events or []):  # oldest first
        changes.setdefault(event["door"], []).append((_local(event["at"]), bool(event["is_open"])))
    periods: Dict[str, List[Tuple[datetime, datetime]]] = {}
    for sensor in status.get("sensors") or []:
        door = sensor["name"]
        own = changes.get(door, [])
        before = api.get_door_events(None, start, sensor_id=sensor["id"], limit=1) or []
        opened = lo if before and before[0]["is_open"] else None
        for at, now_open in own:
            if now_open and opened is None:
                opened = at
            elif not now_open and opened is not None:
                periods.setdefault(door, []).append((opened, at))
                opened = None
        if opened is not None:
            periods.setdefault(door, []).append((opened, hi))
    return periods, changes


def add_door_marks(fig: go.Figure, start: datetime, end: datetime) -> None:
    """Shade the periods a door was open and draw a line at each opening (solid) and closing
    (dotted), across all subplots; hovering the top edge shows the time."""
    periods, changes = door_periods(start, end)
    for i, door in enumerate(sorted(set(periods) | set(changes))):
        color = DOOR_COLORS[i % len(DOOR_COLORS)]
        for opened, closed in periods.get(door, []):
            fig.add_vrect(x0=opened, x1=closed, fillcolor=color, opacity=0.12, line_width=0, layer="below")
        for at, is_open in changes.get(door, []):
            fig.add_vline(x=at, line=dict(color=color, width=1, dash="solid" if is_open else "dot"), opacity=0.7)
        # Hover points along the top edge, and the legend entry
        moments = changes.get(door, [])
        fig.add_trace(go.Scatter(
            x=[at for at, _ in moments] or [None], y=[1] * max(1, len(moments)), yaxis="y99", mode="markers",
            marker=dict(symbol=["triangle-down" if o else "triangle-down-open" for _, o in moments] or None,
                        color=color, size=9),
            name=f"{door} open", legendgroup=f"door-{door}",
            text=[f"{door} {'opened' if o else 'closed'} {at:%a %d.%m. %H:%M:%S}" for at, o in moments],
            hovertemplate="%{text}<extra></extra>",
        ))
    if periods or changes:
        fig.update_layout(yaxis99=dict(overlaying="y", range=[0, 1.02], visible=False, fixedrange=True))


def build_air_chart(selected: List[str], hours: int, doors: bool = True) -> go.Figure:
    """Plot the given timeseries over the last `hours`, one subplot per unit; with `doors`, the
    times the doors were open are marked."""
    if not selected:
        return go.Figure().add_annotation(text="Select at least one signal", showarrow=False)

    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    range_seconds = hours * 3600
    # Smallest averaging bucket that keeps a series at <= ~3000 points (0 = full 2 s resolution)
    bucket = next(
        (b for b in AIR_BUCKETS if range_seconds / max(b, 2) <= 3000), AIR_BUCKETS[-1]
    )

    series_info = {s["name"]: s for s in api.get_timeseries()}
    by_unit: Dict[str, List[Dict[str, Any]]] = {}
    for name in selected:
        data = api.get_timeseries_points(name, start, end, bucket)
        if data and data.get("values"):
            data["description"] = series_info.get(name, {}).get("description") or name
            by_unit.setdefault(data.get("unit") or "", []).append(data)

    if not by_unit:
        return go.Figure().add_annotation(text="No data found for the selected signals and timeframe", showarrow=False)

    units = list(by_unit)
    fig = make_subplots(
        rows=len(units), cols=1, shared_xaxes=True, vertical_spacing=0.06,
        subplot_titles=[AIR_UNIT_TITLES.get(u, u) for u in units],
    )
    for row, unit in enumerate(units, start=1):
        for data in by_unit[unit]:
            times = [datetime.fromisoformat(t).astimezone().replace(tzinfo=None) for t in data["timestamps"]]
            xs, ys = insert_gaps(times, data["values"])
            color = AIR_COLORS.get(data["name"]) or (
                AIR_COLORS["outside"] if data["name"].endswith("_outside") else AIR_COLORS["inside"])
            fig.add_trace(
                go.Scatter(x=xs, y=ys, mode="lines", name=data["description"],
                           line=dict(color=color, width=1.5)),
                row=row, col=1,
            )
        fig.update_yaxes(title_text=unit, row=row, col=1)

    if doors:
        add_door_marks(fig, start, end)

    resolution = "full resolution" if bucket == 0 else f"{bucket // 60} min averages" if bucket >= 60 else f"{bucket} s averages"
    plotted = [d["name"] for unit in units for d in by_unit[unit]]
    if not any(n in AIR_NOT_AIR for n in plotted):
        what = "Air quality"
    elif len(units) == 1:
        what = AIR_UNIT_TITLES.get(units[0], units[0])  # e.g. only the heart rate
    else:
        what = "Air quality and " + ", ".join(AIR_UNIT_TITLES.get(u, u).lower() for u in units
                                               if any(d["name"] in AIR_NOT_AIR for d in by_unit[u]))
    fig.update_layout(
        title=f"{what} ({resolution})",
        template="plotly_white",
        height=max(350, 260 * len(units)),
        margin=dict(l=60, r=20, t=70, b=40),
        legend=dict(orientation="h", y=-0.08),
    )
    return fig


# Caffeine: the level a 100 mg dose reaches, as a yardstick for the chart
CAFFEINE_MARK_MG = 100.0


def _caffeine_bedtime_bits(data: Dict[str, Any]) -> List[str]:
    """What is left at 22:00 of the last evening shown, as a range over the half-life band."""
    band = data.get("band") or {}
    if not (band.get("low") and band.get("high")):
        return []
    times = [datetime.fromisoformat(t) for t in data["timestamps"]]
    evenings = [i for i, t in enumerate(times) if t.hour == 22 and t.minute == 0]
    if not evenings:
        return []
    i, volume = evenings[-1], data.get("volume_l") or 1
    return [f"at 22:00 on {times[i]:%a}: {band['low'][i] * volume:.0f} to {band['high'][i] * volume:.0f} mg "
            f"still in the body (half-life {band['fast_half_life_h']:g} to {band['slow_half_life_h']:g} h)"]


def build_caffeine_chart(data: Optional[Dict[str, Any]]) -> go.Figure:
    """The modelled caffeine level over time, with a marker for every dose."""
    if not data or not data.get("timestamps"):
        return go.Figure().add_annotation(text="No caffeine logged for these days", showarrow=False)
    if not data.get("doses"):
        return go.Figure().add_annotation(
            text="No caffeine food logged for these days (the curve is built from the food diary)",
            showarrow=False)

    times = [datetime.fromisoformat(t) for t in data["timestamps"]]
    values = data["values"]
    volume = data.get("volume_l") or 1
    fig = go.Figure()
    band = data.get("band") or {}
    if band.get("low") and band.get("high"):
        # The half-life is assumed, not measured: the band is where the level may really be
        fast, slow = band.get("fast_half_life_h"), band.get("slow_half_life_h")
        fig.add_trace(go.Scatter(
            x=times, y=band["high"], mode="lines", name=f"half-life {slow:g} h",
            line=dict(color="rgba(139,69,19,0.35)", width=1), showlegend=False,
            hovertemplate=f"slow ({slow:g} h): " + "%{y:.2f} mg/l<extra></extra>"))
        fig.add_trace(go.Scatter(
            x=times, y=band["low"], mode="lines", name=f"Possible range (half-life {fast:g} to {slow:g} h)",
            line=dict(color="rgba(139,69,19,0.35)", width=1), fill="tonexty",
            fillcolor="rgba(139,69,19,0.13)",
            hovertemplate=f"fast ({fast:g} h): " + "%{y:.2f} mg/l<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=times, y=values, mode="lines", name=f"Assumed half-life {data.get('half_life_h'):g} h",
        line=dict(color="saddlebrown", width=2),
        hovertemplate="%{x|%a %H:%M}<br>%{y:.2f} mg/l<br>%{customdata:.0f} mg in the body<extra></extra>",
        customdata=[v * volume for v in values],
    ))

    doses = data.get("doses") or []
    if doses:
        xs = [datetime.fromisoformat(d["at"]) for d in doses]
        ys = []  # each marker sits on the curve, at the step nearest to the dose
        for x in xs:
            i = min(range(len(times)), key=lambda j: abs((times[j] - x).total_seconds()))
            ys.append(values[i])
        text = [f"{d['mg']:.0f} mg, {d['source']}" for d in doses]
        fig.add_trace(go.Scatter(
            x=xs, y=ys, mode="markers", name="Dose",
            marker=dict(color="saddlebrown", size=9, symbol="circle",
                        line=dict(color="white", width=1)),
            text=text, hovertemplate="%{x|%a %H:%M}<br>%{text}<extra></extra>",
        ))

    mark = CAFFEINE_MARK_MG / volume
    fig.add_hline(y=mark, line=dict(color="gray", width=1, dash="dot"),
                  annotation_text="level of a single 100 mg dose", annotation_position="top left",
                  annotation=dict(font=dict(size=11, color="gray")))
    # Nights, so the evening level can be read off against bedtime
    first, last = times[0], times[-1]
    night = datetime.combine(first.date(), time(22, 0))
    while night < last:
        fig.add_vrect(x0=max(night, first), x1=min(night + timedelta(hours=8), last),
                      fillcolor="rgba(70,90,160,0.07)", line_width=0, layer="below")
        night += timedelta(days=1)

    missing = data.get("without_time") or 0
    note = (f", {missing} caffeine food{'s' if missing != 1 else ''} logged without a time, "
            "not in the curve") if missing else ""
    fig.update_layout(
        title=(f"Caffeine in the blood (model, half-life not measured: {data.get('half_life_h')} h "
               f"assumed, {data.get('volume_l')} l volume{note})"),
        template="plotly_white", height=420,
        margin=dict(l=60, r=20, t=70, b=40),
        yaxis_title="mg/l", xaxis_title="",
        legend=dict(orientation="h", y=-0.12),
        hovermode="x unified",
    )
    return fig


def _played_at(runs: List[Dict[str, Any]]) -> List[datetime]:
    """Time of each run (local time of the PC KovaaK's ran on)."""
    return [datetime.fromisoformat(r["played_at"]) if r.get("played_at") else None for r in runs]


KOVAAKS_DAY_MARKS_LIMIT = 3  # day measures are drawn for up to this many challenges at once
KOVAAKS_DAY_START = DAY_START  # days start at 04:00, as in the API (ippolit.day)


def _day_start(day: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), time()) + KOVAAKS_DAY_START


def _add_goal_marks(fig: go.Figure, goal: Dict[str, Any], color: str, best: Optional[float], relative: bool,
                    last_run: Optional[datetime]) -> None:
    """A dotted line on the day a focus started (and ended), and its targets as dashed lines."""
    start = _day_start(goal["started_on"])
    end = _day_start(goal["ended_on"]) + timedelta(days=1) if goal.get("ended_on") else max(
        filter(None, [last_run, datetime.now()]))
    for x in [start] + ([end] if goal.get("ended_on") else []):
        fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=1, xref="x", yref="paper",
                      line=dict(color=color, width=1.5, dash="dot"))
    label = goal.get("cue") or goal["scenario"]
    # written upwards along the line, so it never covers the subplot titles
    fig.add_annotation(x=start, y=0.98, xref="x", yref="paper", yanchor="top", xanchor="right", xshift=-2,
                       textangle=-90, showarrow=False,
                       text=f"focus{' (ended)' if goal.get('ended_on') else ''}: {label[:45]}",
                       font=dict(size=10, color=color))
    target = goal.get("target_score")
    if target is not None and (not relative or best):
        y = target / best * 100 if relative else target
        fig.add_shape(type="line", x0=start, x1=end, y0=y, y1=y, xref="x", yref="y",
                      line=dict(color=color, width=1, dash="dash"))
        fig.add_annotation(x=end, y=y, xref="x", yref="y", xanchor="right", yanchor="bottom", showarrow=False,
                           text=f"target {target:g}", font=dict(size=10, color=color))
    if goal.get("target_accuracy") is not None:
        y = goal["target_accuracy"] * 100
        fig.add_shape(type="line", x0=start, x1=end, y0=y, y1=y, xref="x", yref="y2",
                      line=dict(color=color, width=1, dash="dash"))
        fig.add_annotation(x=end, y=y, xref="x", yref="y2", xanchor="right", yanchor="bottom", showarrow=False,
                           text=f"target {y:g} %", font=dict(size=10, color=color))


def build_kovaaks_chart(scenarios: List[str], colors: Dict[str, str], value: str = "relative",
                        goals: Optional[List[Dict[str, Any]]] = None) -> go.Figure:
    """Score (value "relative": in % of the best score, "score": as is) and accuracy of
    each scenario over time. With few challenges, each day's measure (the middle of its first
    three runs) is drawn as a diamond (hollow: fewer than three runs, not counted); goals of the
    shown challenges get a line on their start and their targets."""
    if not scenarios:
        return go.Figure().add_annotation(text="Select at least one challenge", showarrow=False)

    relative = value == "relative"
    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1,
        subplot_titles=["Score, % of your best" if relative else "Score", "Accuracy, %"],
    )
    # Gray (folded) challenges are drawn first, so the colored ones lie on top
    for rank, name in sorted(enumerate(scenarios), key=lambda item: colors[item[1]] != KOVAAKS_OTHER_COLOR):
        data = api.get_kovaaks_runs(name)
        if not data or not data.get("runs"):
            continue
        runs = data["runs"]
        times = _played_at(runs)
        mode = "lines+markers" if len(runs) <= KOVAAKS_MARKER_LIMIT else "lines"
        style = dict(line=dict(color=colors[name], width=2), marker=dict(size=7, color=colors[name]))
        if relative:
            scores, hover = [r["relative_score"] for r in runs], "%{y:.1f} % (score %{customdata[1]:.1f})"
        else:
            scores, hover = [r["score"] for r in runs], "score %{y:.1f}"
        customdata = [[r["attempt"], r["score"]] for r in runs]
        fig.add_trace(
            go.Scatter(
                x=times, y=scores, mode=mode, name=name, legendgroup=name, legendrank=rank,
                customdata=customdata,
                hovertemplate=hover + "<br>try %{customdata[0]}, %{x|%d.%m.%Y %H:%M}<extra>%{fullData.name}</extra>",
                **style,
            ),
            row=1, col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=times, y=[r["accuracy"] * 100 if r["accuracy"] is not None else None for r in runs],
                mode=mode, name=name, legendgroup=name, showlegend=False, customdata=customdata,
                hovertemplate="%{y:.1f} %<br>try %{customdata[0]}, %{x|%d.%m.%Y %H:%M}<extra>%{fullData.name}</extra>",
                **style,
            ),
            row=2, col=1,
        )
        best = data.get("best_score")
        if len(scenarios) <= KOVAAKS_DAY_MARKS_LIMIT:
            days = [d for d in api.get_kovaaks_daily(name) if d.get("last_counted_at")]
            if days:
                x = [datetime.fromisoformat(d["last_counted_at"]) for d in days]
                symbols = ["diamond" if d["complete"] else "diamond-open" for d in days]
                text = [f"{d['day']}: middle of the first {d['counted_runs']} of {d['runs']} runs"
                        + ("" if d["complete"] else " (fewer than 3: not counted)")
                        + (f", {d['kills']:g} kills" if d.get("kills") else "") for d in days]
                mark = dict(size=12, color=colors[name], symbol=symbols, line=dict(width=1.5, color="#ffffff"))
                day_scores = [(d["score"] / best * 100 if best else None) if relative else d["score"] for d in days]
                fig.add_trace(go.Scatter(
                    x=x, y=day_scores, mode="markers", marker=mark, name=f"{name}: day", legendgroup=name,
                    showlegend=False, text=text, hovertemplate="%{text}<br>%{y:.1f}<extra>day measure</extra>"),
                    row=1, col=1)
                fig.add_trace(go.Scatter(
                    x=x, y=[d["accuracy"] * 100 if d["accuracy"] is not None else None for d in days],
                    mode="markers", marker=mark, name=f"{name}: day", legendgroup=name, showlegend=False,
                    text=text, hovertemplate="%{text}<br>%{y:.1f} %<extra>day measure</extra>"), row=2, col=1)
        for goal in goals or []:
            if goal["scenario"].strip().lower() == name.strip().lower():
                _add_goal_marks(fig, goal, colors[name], best, relative, max(filter(None, times), default=None))

    if relative:
        fig.update_yaxes(ticksuffix=" %", row=1, col=1)
    fig.update_yaxes(ticksuffix=" %", row=2, col=1)
    fig.update_layout(
        template="plotly_white",
        height=650,
        hovermode="closest",
        margin=dict(l=60, r=20, t=40, b=40),
        legend=dict(orientation="h", y=-0.12),
        showlegend=len(scenarios) > 1,
    )
    return fig


def build_viscose_grid(benchmark: List[Dict[str, Any]], value: str) -> go.Figure:
    """One small chart per scenario of the benchmark (in its order): score or % of the best
    over time, colored by category."""
    relative = value == "relative"
    rows = -(-len(benchmark) // VISCOSE_GRID_COLUMNS)
    fig = make_subplots(
        rows=rows, cols=VISCOSE_GRID_COLUMNS, vertical_spacing=0.45 / rows, horizontal_spacing=0.06,
        subplot_titles=[f"{s['name']}<br><span style='font-size:10px;color:#898781'>"
                        f"{s['category']} · {s['subcategory']}</span>" for s in benchmark],
    )
    for i, scenario in enumerate(benchmark):
        row, col = i // VISCOSE_GRID_COLUMNS + 1, i % VISCOSE_GRID_COLUMNS + 1
        color = VISCOSE_CATEGORY_COLORS.get(scenario["category"], KOVAAKS_OTHER_COLOR)
        data = api.get_kovaaks_runs(scenario["name"]) if scenario["runs"] else None
        runs = (data or {}).get("runs") or []
        if not runs:
            # Plotly does not draw the axes of a subplot without data, so the note is placed
            # in the middle of the subplot's area on the page
            axis = "" if i == 0 else str(i + 1)
            x_domain, y_domain = fig.layout[f"xaxis{axis}"].domain, fig.layout[f"yaxis{axis}"].domain
            fig.add_annotation(text="not played yet", showarrow=False, font=dict(color="#898781"),
                               xref="paper", yref="paper",
                               x=sum(x_domain) / 2, y=sum(y_domain) / 2)
            fig.update_xaxes(showticklabels=False, row=row, col=col)
            fig.update_yaxes(showticklabels=False, row=row, col=col)
            continue
        fig.add_trace(
            go.Scatter(
                x=_played_at(runs), y=[r["relative_score"] if relative else r["score"] for r in runs],
                mode="lines+markers" if len(runs) <= KOVAAKS_MARKER_LIMIT else "lines",
                line=dict(color=color, width=1.5), marker=dict(size=5, color=color), showlegend=False,
                name=scenario["name"], customdata=[r["attempt"] for r in runs],
                hovertemplate=("%{y:.1f} %" if relative else "score %{y:.1f}")
                + "<br>try %{customdata}, %{x|%d.%m.%Y %H:%M}<extra>%{fullData.name}</extra>",
            ),
            row=row, col=col,
        )
        if relative:
            fig.update_yaxes(ticksuffix=" %", row=row, col=col)
    fig.update_xaxes(tickformat="%d.%m.", nticks=4)
    fig.update_yaxes(nticks=4)
    fig.update_annotations(font_size=11)
    fig.update_layout(template="plotly_white", height=210 * rows, margin=dict(l=50, r=20, t=50, b=30))
    return fig


def build_viscose_radar(benchmark: List[Dict[str, Any]], value: str) -> go.Figure:
    """One axis per subcategory of the benchmark, on the benchmark's 0-100 % scale
    (unplayed scenarios count as 0). value "best": the best scores; "last": the best scores
    and, on top, the score of the last run of each scenario."""
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for s in benchmark:
        groups.setdefault((s["category"], s["subcategory"]), []).append(s)
    if not any(s.get("runs") for s in benchmark):
        return go.Figure().add_annotation(text="No runs yet", showarrow=False)

    def fmt(percent: Optional[float], score: Optional[float]) -> str:
        return "–" if percent is None else f"{percent:.0f} % ({score:g})"

    labels, best, last, best_hover, last_hover = [], [], [], [], []
    for (category, subcategory), scenarios in groups.items():
        labels.append(f"{subcategory.strip()}<br><span style='font-size:10px;color:#898781'>{category}</span>")
        best.append(sum(s.get("benchmark_percent") or 0 for s in scenarios) / len(scenarios))
        last.append(sum(s.get("last_percent") or 0 for s in scenarios) / len(scenarios))
        title = f"{category} · {subcategory.strip()}<br>"
        best_hover.append(title + "<br>".join(
            f"{s['name']}: {fmt(s.get('benchmark_percent'), s.get('best_score'))}" for s in scenarios))
        last_hover.append(title + "<br>".join(
            f"{s['name']}: {fmt(s.get('last_percent'), s.get('last_score'))}"
            + (f", {datetime.fromisoformat(s['last_played']).strftime('%d.%m.')}" if s.get("last_played") else "")
            for s in scenarios))

    def trace(values, hover, name, color, fill):
        return go.Scatterpolar(
            r=values + values[:1], theta=labels + labels[:1], name=name, fill="toself", mode="lines+markers",
            line=dict(color=color, width=2), marker=dict(size=6, color=color), fillcolor=fill,
            customdata=hover + hover[:1], hovertemplate=f"{name}: %{{r:.0f}} %<br>%{{customdata}}<extra></extra>",
        )

    fig = go.Figure(trace(best, best_hover, "Best", VISCOSE_RADAR_COLOR, "rgba(42, 120, 214, 0.2)"))
    if value == "last":
        fig.add_trace(trace(last, last_hover, "Last run", "#eb6834", "rgba(235, 104, 52, 0.12)"))
    fig.update_layout(
        template="plotly_white", height=520, showlegend=value == "last",
        legend=dict(orientation="h", x=0.5, xanchor="center", y=-0.08),
        margin=dict(l=90, r=90, t=40, b=40),
        # The percent axis between the first two subcategories, so it does not cover a label
        polar=dict(radialaxis=dict(range=[0, 100], ticksuffix=" %", angle=90 - 180 / len(labels),
                                   tickangle=90 - 180 / len(labels), tickvals=[20, 40, 60, 80],
                                   tickfont=dict(size=10, color="#898781")),
                   angularaxis=dict(direction="clockwise", rotation=90)),
    )
    return fig


def build_viscose_days(days: List[Dict[str, Any]]) -> go.Figure:
    """Per day the average of all runs of the benchmark's scenarios, in % of the best score."""
    if not days:
        return go.Figure().add_annotation(text="No runs yet", showarrow=False)
    fig = go.Figure(go.Scatter(
        x=[d["day"] for d in days], y=[d["average_percent"] for d in days], mode="lines+markers",
        line=dict(color=VISCOSE_RADAR_COLOR, width=2), marker=dict(size=7, color=VISCOSE_RADAR_COLOR),
        customdata=[[d["runs"], d["scenarios"]] for d in days],
        hovertemplate="%{x|%a %d.%m.%Y}: %{y:.1f} %<br>%{customdata[0]} runs of %{customdata[1]} scenarios<extra></extra>",
    ))
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_yaxes(ticksuffix=" %")
    fig.update_layout(template="plotly_white", height=520, margin=dict(l=60, r=20, t=30, b=40))
    return fig


def viscose_table(benchmark: List[Dict[str, Any]]) -> pd.DataFrame:
    """The scenarios of the benchmark with tries, best score and last play."""
    return pd.DataFrame(
        [{
            "Category": s["category"],
            "Subcategory": s["subcategory"],
            "Scenario": s["name"],
            "Tries": s["runs"],
            "Best score": f"{s['best_score']:.1f}" if s.get("best_score") is not None else "",
            "Last played": datetime.fromisoformat(s["last_played"]).strftime("%d.%m.%Y")
            if s.get("last_played") else "",
            "Benchmark scale": f"{s['benchmark_percent']:.0f} %" if s.get("benchmark_percent") is not None else "",
            "Last 7 days": f"{s['recent_percent']:.0f} % of best ({s['recent_runs']})"
            if s.get("recent_percent") is not None else "",
        } for s in benchmark],
        columns=["Category", "Subcategory", "Scenario", "Tries", "Best score", "Last played",
                 "Benchmark scale", "Last 7 days"],
    )


def fetch_and_save_ultrahuman_sleep(target_date: date) -> int:
    """
    Fetch health data from Ultrahuman API for a specific date
    
    Args:
        target_date: The date to fetch health data for
        
    Returns:
        Number of health records successfully imported
    """
    import os
    
    # Read Ultrahuman API credentials from keys.json
    try:
        with open("keys.json", encoding="utf-8") as f:
            keys_data = json.load(f)
        
        ultrahuman_token = keys_data.get("ultrahuman")
        if not ultrahuman_token:
            raise ValueError("ultrahuman key not found in keys.json")
            
    except FileNotFoundError:
        raise ValueError("keys.json file not found. Please create it with your Ultrahuman API key.")
    except json.JSONDecodeError:
        raise ValueError("Invalid JSON format in keys.json file.")
    
    # Ultrahuman API configuration
    url = "https://partner.ultrahuman.com/api/v1/partner/daily_metrics"
    headers = {
        "Authorization": f"{ultrahuman_token}"
    }
    
    params = {
        "date": target_date.isoformat()
    }
    
    # Get data type IDs for all metrics we want to save
    data_types = api.get_data_types()
    type_ids = {}
    
    # Map data type names to IDs
    for dt in data_types:
        name = dt.get("name")
        if name in ["sleep_hours", "sleep_hours_actual", "sleep_phase_rem", 
                   "sleep_phase_light", "sleep_phase_deep", "vo2_max", "temperature"]:
            type_ids[name] = dt.get("id")
    
    try:
        # Fetch health data from Ultrahuman API for the specific date
        response = requests.get(url, params=params, headers=headers)
        response.raise_for_status()
        data = response.json()["data"]["metrics"][params["date"]]

        imported_count = 0
        
        # Process sleep data (index 7 contains sleep stages)
        if isinstance(data, list) and len(data) >= 8:
            try:
                sleep_data = data[7]["object"]
                sleep_stages = sleep_data.get("sleep_stages", [])
                
                if len(sleep_stages) >= 4:
                    # Calculate sleep durations (convert seconds to hours)
                    deep_time = sleep_stages[0]["stage_time"] / 3600     # Deep sleep
                    light_time = sleep_stages[1]["stage_time"] / 3600    # Light sleep  
                    rem_time = sleep_stages[2]["stage_time"] / 3600      # REM sleep
                    awake_time = sleep_stages[3]["stage_time"] / 3600    # Awake time
                    
                    # Total sleep time (including awake periods)
                    total_sleep = deep_time + light_time + rem_time + awake_time
                    # Actual sleep time (excluding awake periods)
                    actual_sleep = deep_time + light_time + rem_time
                    
                    # Save sleep metrics
                    sleep_metrics = {
                        "sleep_hours": total_sleep,
                        "sleep_hours_actual": actual_sleep,
                        "sleep_phase_deep": deep_time,
                        "sleep_phase_light": light_time,
                        "sleep_phase_rem": rem_time
                    }
                    for metric_name, value in sleep_metrics.items():
                        if metric_name in type_ids:
                            if api.update_scalar_entry(type_ids[metric_name], target_date, value):
                                imported_count += 1
            except (KeyError, IndexError, TypeError) as e:
                print(f"Error processing sleep data: {e}")
        
        # Process VO2 Max data (index 12)
        if isinstance(data, list) and len(data) >= 13:
            try:
                vo2_data = data[12]["object"]
                vo2_value = vo2_data.get("value")
                if vo2_value is not None and "vo2_max" in type_ids:
                    if api.update_scalar_entry(type_ids["vo2_max"], target_date, float(vo2_value)):
                        imported_count += 1
            except (KeyError, IndexError, TypeError) as e:
                print(f"Error processing VO2 Max data: {e}")
        
        # Process temperature data (index 1)
        if isinstance(data, list) and len(data) >= 2:
            try:
                temp_data = data[1]["object"]
                temp_values = [v["value"] for v in temp_data.get("values", [])]
                if temp_values and "temperature" in type_ids:
                    avg_temp = sum(temp_values) / len(temp_values)
                    if api.update_scalar_entry(type_ids["temperature"], target_date, avg_temp):
                        imported_count += 1
            except (KeyError, IndexError, TypeError) as e:
                print(f"Error processing temperature data: {e}")
                
        return imported_count
            
    except requests.exceptions.RequestException as e:
        raise Exception(f"Failed to fetch data from Ultrahuman API: {e}")


def get_all_dates_from_database() -> List[date]:
    """
    Get all unique dates that exist in the database from any entry type.
    
    Returns:
        List of unique dates sorted chronologically
    """
    try:
        # Get all data types first  
        data_types = api.get_data_types()
        all_dates = set()
        
        # Check each data type for existing entries
        for dt in data_types:
            data_type_id = dt.get("id")
            data_kind = dt.get("data_kind")
            
            if not data_type_id or not data_kind:
                continue
                
            try:
                # Get entries for this data type - we'll use a broad date range
                # and extract dates from the response
                start_date = date(2020, 1, 1) 
                end_date = date(2030, 12, 31)
                
                # Try to get a summary for a range and extract dates
                # Since we don't have a direct "get all dates" endpoint,
                # we'll try a different approach - check recent dates
                current = current_day()
                for days_back in range(365):  # Check last year
                    check_date = current - timedelta(days=days_back)
                    try:
                        summary = api.get_daily_summary(check_date)
                        # Check if this date has any actual data
                        has_data = False
                        
                        if data_kind == "scalar":
                            scalars = summary.get("scalars", {})
                            if dt.get("name") in scalars:
                                scalar_data = scalars[dt.get("name")]
                                if scalar_data.get("value") is not None:
                                    has_data = True
                                    
                        elif data_kind == "array":
                            arrays = summary.get("arrays", {})
                            if dt.get("name") in arrays:
                                array_data = arrays[dt.get("name")]
                                if array_data.get("values") and len(array_data.get("values", [])) > 0:
                                    has_data = True
                                    
                        elif data_kind == "boolean":
                            tasks = summary.get("tasks", {})
                            if dt.get("name") in tasks:
                                has_data = True
                        
                        if has_data:
                            all_dates.add(check_date)
                            
                    except Exception:
                        # No data for this date, continue
                        continue
                        
            except Exception as e:
                print(f"Error checking dates for {dt.get('name')}: {e}")
                continue
        
        # Convert to sorted list
        return sorted(list(all_dates))
        
    except Exception as e:
        print(f"Error getting dates from database: {e}")
        return []

def _local(utc_text: Optional[str]) -> Optional[datetime]:
    """API time (naive UTC, ISO) as naive local time."""
    if not utc_text:
        return None
    return datetime.fromisoformat(utc_text).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def sleep_clock(value: Optional[float]) -> str:
    """A time of day from hours after midnight: 24.5 is 00:30, 22.0 is 22:00."""
    if value is None:
        return "—"
    minutes = round(value * 60) % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def sleep_nights(series: Dict[str, Dict[date, float]]) -> List[date]:
    """Every night that has any value at all, oldest first."""
    return sorted({night for values in series.values() for night in values})


def build_sleep_chart(series: Dict[str, Dict[date, float]]) -> go.Figure:
    """The phases of each night as stacked bars, with the total on top, and the clock times."""
    nights = sleep_nights(series)
    if not nights:
        return go.Figure().add_annotation(
            text="No sleep recorded in this range (it comes from the Google Health sync).",
            showarrow=False)
    clock = {name: series.get(name, {}) for name in SLEEP_CLOCK if series.get(name)}
    rows = 2 if clock else 1
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.12,
                        subplot_titles=["Hours slept", "Bedtime and wake-up"] if clock else None)
    for name, (label, color) in SLEEP_PHASES.items():
        values = series.get(name, {})
        if values:
            fig.add_trace(go.Bar(
                x=nights, y=[values.get(night) for night in nights], name=label,
                marker_color=color, hovertemplate="%{y:.2f} h<extra>" + label + "</extra>",
            ), row=1, col=1)
    for name, label, color, dash in ((SLEEP_TOTAL, "Total (with awake)", SLEEP_TOTAL_COLOR, None),
                                     (SLEEP_ACTUAL, "Asleep", SLEEP_ACTUAL_COLOR, "dot")):
        values = series.get(name, {})
        if values:
            fig.add_trace(go.Scatter(
                x=nights, y=[values.get(night) for night in nights], name=label, mode="lines+markers",
                line=dict(color=color, width=2, dash=dash), marker=dict(size=5),
                hovertemplate="%{y:.2f} h<extra>" + label + "</extra>",
            ), row=1, col=1)
    fig.update_yaxes(title_text="hours", rangemode="tozero", row=1, col=1)
    if clock:
        for name, values in clock.items():
            label, color = SLEEP_CLOCK[name]
            fig.add_trace(go.Scatter(
                x=nights, y=[values.get(night) for night in nights], name=label, mode="lines+markers",
                line=dict(color=color, width=2), marker=dict(size=5),
                customdata=[sleep_clock(values.get(night)) for night in nights],
                hovertemplate="%{customdata}<extra>" + label + "</extra>",
            ), row=2, col=1)
        shown = [v for values in clock.values() for v in values.values()]
        low, high = int(min(shown)) - 1, int(max(shown)) + 2
        ticks = list(range(low - low % 2, high, 2))
        fig.update_yaxes(title_text="time of day", tickmode="array", tickvals=ticks,
                         ticktext=[sleep_clock(t) for t in ticks], row=2, col=1)
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_layout(barmode="stack", template="plotly_white", height=620 if clock else 400,
                      margin=dict(l=60, r=20, t=40, b=40), legend=dict(orientation="h", y=1.1),
                      bargap=0.25)
    return fig


def sleep_table(series: Dict[str, Dict[date, float]]) -> pd.DataFrame:
    """One row a night, newest first."""
    rows = []
    for night in reversed(sleep_nights(series)):
        def hours(name):
            value = series.get(name, {}).get(night)
            return None if value is None else round(value, 2)
        rows.append({
            "night": night.strftime("%a %d.%m.%Y"),
            "bedtime": sleep_clock(series.get("sleep_start", {}).get(night)),
            "wake-up": sleep_clock(series.get("sleep_end", {}).get(night)),
            "hours": hours(SLEEP_TOTAL), "asleep": hours(SLEEP_ACTUAL),
            "deep": hours("sleep_phase_deep"), "light": hours("sleep_phase_light"),
            "REM": hours("sleep_phase_rem"),
        })
    return pd.DataFrame(rows)


def build_laundry_chart(runs: List[Dict[str, Any]], days: int) -> go.Figure:
    """Runs per day (up to 31 days) or week per machine, and the energy used if reported."""
    if not runs:
        return go.Figure().add_annotation(
            text="No runs recorded yet. Runs are recorded while the API runs.", showarrow=False)
    weekly = days == 0 or days > 31
    by_bucket: Dict[str, Dict[date, Dict[str, float]]] = {}
    for run in runs:
        if run.get("duration_minutes") is not None and run["duration_minutes"] < LAUNDRY_MIN_RUN_MINUTES:
            continue
        day = (_local(run["started_at"]) - LAUNDRY_DAY_START).date()
        bucket = day - timedelta(days=day.weekday()) if weekly else day
        totals = by_bucket.setdefault(run["device"], {}).setdefault(bucket, {"runs": 0, "kwh": 0.0, "has_kwh": 0})
        totals["runs"] += 1
        if run.get("energy_kwh") is not None:
            totals["kwh"] += run["energy_kwh"]
            totals["has_kwh"] = 1
    with_energy = any(t["has_kwh"] for buckets in by_bucket.values() for t in buckets.values())
    fig = make_subplots(
        rows=2 if with_energy else 1, cols=1, shared_xaxes=True, vertical_spacing=0.12,
        subplot_titles=["Runs", "Energy"] if with_energy else None,
    )
    for device in sorted(by_bucket, key=lambda d: list(LAUNDRY_COLORS).index(d) if d in LAUNDRY_COLORS else 99):
        buckets = sorted(by_bucket[device].items())
        color = LAUNDRY_COLORS.get(device, KOVAAKS_OTHER_COLOR)
        name = LAUNDRY_NAMES.get(device, device)
        fig.add_trace(go.Bar(
            x=[b for b, _ in buckets], y=[t["runs"] for _, t in buckets], name=name, legendgroup=device,
            marker_color=color, hovertemplate="%{y} runs<extra>" + name + "</extra>",
        ), row=1, col=1)
        if with_energy:
            energy = [(b, t["kwh"]) for b, t in buckets if t["has_kwh"]]
            fig.add_trace(go.Bar(
                x=[b for b, _ in energy], y=[k for _, k in energy], name=name, legendgroup=device,
                marker_color=color, showlegend=False, hovertemplate="%{y:.2f} kWh<extra>" + name + "</extra>",
            ), row=2, col=1)
    fig.update_yaxes(title_text="runs per week" if weekly else "runs per day", rangemode="tozero",
                     dtick=1 if not weekly else None, row=1, col=1)
    if with_energy:
        fig.update_yaxes(title_text="kWh", rangemode="tozero", row=2, col=1)
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_layout(
        barmode="group", template="plotly_white", height=560 if with_energy else 360,
        margin=dict(l=60, r=20, t=40, b=40), legend=dict(orientation="h", y=1.12),
        bargap=0.25,
    )
    return fig


def laundry_table(runs: List[Dict[str, Any]]) -> pd.DataFrame:
    """The runs as a table, newest first."""
    rows = []
    for run in runs:
        start, end = _local(run["started_at"]), _local(run.get("ended_at"))
        settings_text = ", ".join(x for x in [
            f"{run['temperature']:g} °C" if run.get("temperature") is not None else None,
            f"{run['spin_speed']} rpm" if run.get("spin_speed") else None,
            run.get("drying_step"),
        ] if x)
        rows.append({
            "Start": start.strftime("%a %d.%m. %H:%M"),
            "Machine": LAUNDRY_NAMES.get(run["device"], run["device"]),
            "Program": run.get("program") or "",
            "Settings": settings_text,
            "Duration": f"{int(run['duration_minutes']) // 60}:{int(run['duration_minutes']) % 60:02d} h"
                        if run.get("duration_minutes") is not None else "running",
            "Energy (kWh)": f"{run['energy_kwh']:.2f}" if run.get("energy_kwh") is not None else "",
            "Water (l)": f"{run['water_l']:g}" if run.get("water_l") is not None else "",
            "End": run.get("end_status") or "",
        })
    return pd.DataFrame(rows, columns=["Start", "Machine", "Program", "Settings", "Duration",
                                       "Energy (kWh)", "Water (l)", "End"])


def laundry_device_details(device: Dict[str, Any], now: Optional[datetime] = None) -> List[str]:
    """Program, phase and when a running program should be ready, from GET /laundry/devices:
    ["Cottons", "Spin", "ready about 16:40 (in 25 min)"]. The end is the API's estimated_end
    (local time with offset); an old report says so instead of promising a time."""
    now = now or datetime.now().astimezone()
    details = [x for x in [device.get("program"), device.get("phase")] if x]
    end_text = device.get("estimated_end")
    if end_text:
        end = datetime.fromisoformat(end_text).astimezone()
        left = (end - now).total_seconds()
        if left > 0:
            ready = f"ready about {end:%H:%M} (in {_span_text(left)})"
        else:
            ready = f"should be ready by now (about {end:%H:%M})"
        details.append(ready)
    elif device.get("remaining_minutes"):
        minutes = device["remaining_minutes"]
        details.append(f"{minutes // 60}:{minutes % 60:02d} h left")
    if device.get("stale"):
        received = _local(device.get("received_at"))
        details.append(f"last report {received:%H:%M}, may be out of date" if received
                       else "may be out of date")
    return details


def _span_text(seconds: Optional[float]) -> str:
    """A length of time for people: 45 s, 12 min, 3:05 h, 2 d 4 h."""
    if seconds is None:
        return ""
    seconds = max(0, seconds)
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60}:{minutes % 60:02d} h"
    return f"{minutes // 1440} d {minutes % 1440 // 60} h"


def presence_periods(signal: Dict[str, Any], start: datetime) -> List[Tuple[datetime, datetime]]:
    """Indoors periods of a presence signal read with start/end, as naive local times."""
    lo = start.astimezone().replace(tzinfo=None)
    periods, since = [], lo if signal.get("indoors_at_start") else None
    for change in signal.get("changes") or []:
        at = _local(change["at"])
        if change["indoors"] and since is None:
            since = at
        elif not change["indoors"] and since is not None:
            periods.append((since, at))
            since = None
    if since is not None:
        periods.append((since, datetime.now()))
    return periods


def build_doors_chart(days: int) -> go.Figure:
    """When each door was open and each presence signal indoors (top), and how long each door
    was open per day (bottom)."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    periods, changes = door_periods(start, end)
    doors = sorted(set(periods) | set(changes))
    signals = api.get_presence(start, end) or []
    if not doors and not signals:
        return go.Figure().add_annotation(
            text="No door changes in this timeframe. They are recorded while the API runs.", showarrow=False)
    fig = make_subplots(rows=2, cols=1, vertical_spacing=0.16, row_heights=[0.4, 0.6],
                        subplot_titles=["When it was open", "Time open per day"])
    first = start.astimezone().replace(tzinfo=None).date()
    all_days = [first + timedelta(days=k) for k in range((datetime.now().date() - first).days + 1)]
    for i, door in enumerate(doors):
        color = DOOR_COLORS[i % len(DOOR_COLORS)]
        xs, ys, text = [], [], []
        hours: Dict[date, float] = {}
        for opened, closed in periods.get(door, []):
            xs += [opened, closed, None]
            ys += [door, door, None]
            label = f"{door}: open {opened:%a %d.%m. %H:%M} to {closed:%H:%M} ({_span_text((closed - opened).total_seconds())})"
            text += [label, label, None]
            moment = opened  # split at midnight, so each day gets its own part
            while moment < closed:
                day_end = datetime.combine(moment.date() + timedelta(days=1), datetime.min.time())
                part_end = min(closed, day_end)
                hours[moment.date()] = hours.get(moment.date(), 0) + (part_end - moment).total_seconds() / 3600
                moment = part_end
        fig.add_trace(go.Scatter(x=xs or [None], y=ys or [door], text=text or [None], mode="lines",
                                 line=dict(color=color, width=16), name=door, legendgroup=door,
                                 hovertemplate="%{text}<extra></extra>"),
                      row=1, col=1)
        fig.add_trace(go.Bar(x=all_days, y=[round(hours.get(d, 0), 2) for d in all_days], name=door,
                             legendgroup=door, showlegend=False, marker_color=color,
                             text=[_span_text(hours[d] * 3600) if hours.get(d) else "" for d in all_days],
                             textposition="none",
                             hovertemplate="%{x|%a %d.%m.}: %{text}<extra>" + door + "</extra>"),
                      row=2, col=1)
    for signal in signals:
        xs, ys, text = [], [], []
        for since, until in presence_periods(signal, start):
            xs += [since, until, None]
            ys += [signal["name"], signal["name"], None]
            label = f"{signal['name']}: {since:%a %d.%m. %H:%M} to {until:%H:%M} ({_span_text((until - since).total_seconds())})"
            text += [label, label, None]
        fig.add_trace(go.Scatter(x=xs or [None], y=ys or [signal["name"]], text=text or [None], mode="lines",
                                 line=dict(color=PRESENCE_COLOR, width=16), name=signal["name"],
                                 hovertemplate="%{text}<extra></extra>"),
                      row=1, col=1)
    fig.update_xaxes(type="date", range=[start.astimezone().replace(tzinfo=None), datetime.now()], row=1, col=1)
    fig.update_xaxes(tickformat="%d.%m.", row=2, col=1)
    fig.update_yaxes(title_text="hours", rangemode="tozero", row=2, col=1)
    fig.update_layout(template="plotly_white", height=520, barmode="group", bargap=0.25,
                      margin=dict(l=90, r=20, t=40, b=40), legend=dict(orientation="h", y=-0.12))
    return fig


def presence_openings(signal: Dict[str, Any], events: List[Dict[str, Any]]) -> Any:
    """The openings of a presence signal's door, newest first, each with a checkbox "not leaving"
    and the state the signal had after it."""
    after = {c["event_id"]: c["indoors"] for c in signal.get("changes") or [] if c.get("event_id")}
    first_set = min((c["at"] for c in signal.get("changes") or [] if c["cause"] == "set"), default=None)
    rows = []
    for event in events:
        if event["sensor_id"] != signal["sensor_id"] or not event["is_open"]:
            continue
        before_start = signal.get("indoors_at_start") is None and first_set is not None and event["at"] < first_set
        if event.get("not_leaving"):
            result = ui.span("not counted", class_="text-muted")
        elif event["id"] in after:
            result = ui.span("indoors" if after[event["id"]] else "away",
                             class_="text-success" if after[event["id"]] else "text-danger")
        else:
            result = ui.span("before the start" if before_start else "", class_="text-muted")
        rows.append(ui.tags.tr(
            ui.tags.td(_local(event["at"]).strftime("%a %d.%m. %H:%M:%S")),
            ui.tags.td(_span_text(event.get("open_seconds")) if event.get("open_seconds") is not None else "open"),
            ui.tags.td(ui.tags.input(
                type="checkbox", class_="form-check-input", checked=bool(event.get("not_leaving")) or None,
                onchange="Shiny.setInputValue('door_not_leaving', {value: {id: " + str(event["id"]) +
                         ", not_leaving: this.checked}, at: Date.now()}, {priority: 'event'})")),
            ui.tags.td(result),
        ))
    if not rows:
        return ui.p(f"No openings of the {signal['door'].lower()} in this timeframe.", class_="text-muted")
    return ui.tags.table(
        ui.tags.thead(ui.tags.tr(ui.tags.th("Opened"), ui.tags.th("Open for"), ui.tags.th("Not leaving"),
                                 ui.tags.th(f"{signal['name']} after"))),
        ui.tags.tbody(*rows),
        class_="table table-sm",
    )


def doors_table(events: List[Dict[str, Any]]) -> pd.DataFrame:
    """Openings and closings as a table, newest first."""
    rows = []
    for event in events:
        at = _local(event["at"])
        rows.append({
            "Time": at.strftime("%a %d.%m. %H:%M:%S"),
            "Door": event["door"],
            "Change": ("opened" if event["is_open"] else "closed") + (" (seen late)" if event.get("late") else ""),
            "Open for": _span_text(event.get("open_seconds")) if event["is_open"] else "",
        })
    return pd.DataFrame(rows, columns=["Time", "Door", "Change", "Open for"])


def plain_markdown(text: str) -> List[Any]:
    """Headings, bullet lists and paragraphs of a note as tags. The text was written by a
    language model, so nothing in it is taken as HTML: every piece goes in as plain text."""
    blocks: List[Any] = []
    bullets: List[Any] = []
    for line in (text or "").splitlines() + [""]:
        line = line.strip()
        if line.startswith("<!--"):
            continue  # the tool's own remark about which model wrote it
        bullet = line[2:].strip() if line[:2] in ("- ", "* ") else None
        if bullet is None and bullets:
            blocks.append(ui.tags.ul(*bullets, class_="mb-2"))
            bullets = []
        if bullet is not None:
            bullets.append(ui.tags.li(bullet.replace("**", "")))
        elif line.startswith("#"):
            blocks.append(ui.div(line.lstrip("#").strip(), class_="fw-bold mt-2"))
        elif line:
            blocks.append(ui.p(line.replace("**", ""), class_="mb-2"))
    return blocks


def raw_transcript(text: str, merged: bool) -> List[Any]:
    """The raw transcript, word for word. In a merged note the merge put a line
    "## <title> · <time>" before each note's transcript: those become headings; nothing else of
    the transcript is read as Markdown (it is what the speech model heard)."""
    if not merged:
        return [ui.p(text, class_="mt-2 small")]
    blocks: List[Any] = []
    for part in re.split(r"\n\s*\n", text or ""):
        part = part.strip()
        if part.startswith("## ") and "\n" not in part:
            blocks.append(ui.div(part[3:].strip(), class_="fw-bold small mt-3 mb-1"))
        elif part:
            blocks.append(ui.p(part, class_="small mb-2"))
    return [ui.div(*blocks, class_="mt-2")]


def note_card(note: Dict[str, Any], picked: bool = False) -> Any:
    """One dictated note: a checkbox to choose it for merging, title, when, its summary, and the
    texts folded away below. A merged note also names its source notes and can be undone."""
    recorded = datetime.fromisoformat(note["recorded_at"])
    facts = [x for x in [
        recorded.strftime("%a %d.%m.%Y %H:%M"),
        f"{note['audio_seconds'] / 60:.1f} min" if note.get("audio_seconds") else None,
        f"{note['words']} words" if note.get("words") else None,
    ] if x]
    summary = note.get("summary")
    # the summary begins with the title as a heading: not shown twice
    if summary and note.get("title"):
        lines = summary.splitlines()
        if lines and lines[0].lstrip("#").strip() == note["title"]:
            summary = "\n".join(lines[1:])
    folded = []
    if note.get("text"):
        folded.append(ui.tags.details(ui.tags.summary("Tidied text", class_="text-muted small"),
                                      ui.div(*plain_markdown(note["text"]), class_="mt-2")))
    if note.get("transcript"):
        folded.append(ui.tags.details(ui.tags.summary("Raw transcript", class_="text-muted small"),
                                      *raw_transcript(note["transcript"], bool(note.get("merged_from")))))
    merged_from = note.get("merged_from") or []
    merged_line = None
    if merged_from:
        names = [f"{s.get('title') or s['key']} ({datetime.fromisoformat(s['recorded_at']):%d.%m. %H:%M})"
                 for s in merged_from]
        merged_line = ui.div(
            ui.span(f"Merged from {len(merged_from)} notes: " + "; ".join(names), class_="me-2"),
            ui.tags.button("Undo merge", type="button", class_="btn btn-sm btn-outline-secondary py-0",
                           onclick=click_js("note_unmerge", int(note["id"]))),
            class_="small text-muted mb-2",
        )
    return ui.card(
        ui.card_header(
            ui.tags.input(type="checkbox", class_="form-check-input me-2", checked="checked" if picked else None,
                          title="Choose for merging", onclick=click_js("note_pick", int(note["id"])),
                          style="cursor: pointer;"),
            ui.tags.strong(note.get("title") or "Note without a summary"),
            ui.span(" merged", class_="badge text-bg-secondary ms-2") if merged_from else None,
            ui.span("  " + " · ".join(facts), class_="text-muted small"),
        ),
        merged_line,
        ui.div(*plain_markdown(summary)) if summary
        else ui.p(note.get("excerpt") or "", class_="text-muted"),
        *folded,
    )


def build_vacuum_chart(runs: List[Dict[str, Any]], days: int) -> go.Figure:
    """Cleaning runs and cleaned area per day (up to 31 days) or week."""
    counted = [run for run in runs if run.get("counted")]
    if not counted:
        return go.Figure().add_annotation(
            text="No cleaning runs recorded yet. Runs are recorded while the API runs.", showarrow=False)
    weekly = days == 0 or days > 31
    buckets: Dict[date, Dict[str, float]] = {}
    for run in counted:
        day = (_local(run["started_at"]) - LAUNDRY_DAY_START).date()
        bucket = day - timedelta(days=day.weekday()) if weekly else day
        totals = buckets.setdefault(bucket, {"runs": 0, "area": 0.0, "minutes": 0.0})
        totals["runs"] += 1
        totals["area"] += run.get("area_m2") or 0
        totals["minutes"] += run.get("cleaning_minutes") or 0
    ordered = sorted(buckets.items())
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.12, subplot_titles=["Runs", "Area"])
    fig.add_trace(go.Bar(x=[b for b, _ in ordered], y=[t["runs"] for _, t in ordered], marker_color=VACUUM_COLOR,
                         hovertemplate="%{y} runs<extra></extra>"), row=1, col=1)
    fig.add_trace(go.Bar(x=[b for b, _ in ordered], y=[t["area"] for _, t in ordered], marker_color=VACUUM_COLOR,
                         customdata=[t["minutes"] for _, t in ordered],
                         hovertemplate="%{y:.0f} m² in %{customdata:.0f} min<extra></extra>"), row=2, col=1)
    fig.update_yaxes(title_text="runs per week" if weekly else "runs per day", rangemode="tozero",
                     dtick=1 if not weekly else None, row=1, col=1)
    fig.update_yaxes(title_text="m²", rangemode="tozero", row=2, col=1)
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_layout(template="plotly_white", height=560, margin=dict(l=60, r=20, t=40, b=40),
                      showlegend=False, bargap=0.25)
    return fig


def vacuum_table(runs: List[Dict[str, Any]]) -> pd.DataFrame:
    """The cleaning runs as a table, newest first."""
    rows = []
    for run in runs:
        battery = (f"{run['battery_start']} → {run['battery_end']} %"
                   if run.get("battery_start") is not None and run.get("battery_end") is not None else "")
        rows.append({
            "Start": _local(run["started_at"]).strftime("%a %d.%m. %H:%M"),
            "Cleaning (min)": f"{run['cleaning_minutes']:g}" if run.get("cleaning_minutes") is not None else "",
            "Area (m²)": f"{run['area_m2']:g}" if run.get("area_m2") is not None else "",
            "Start to end": _hours_minutes(run["duration_minutes"]) if run.get("duration_minutes") is not None else "",
            "Battery": battery,
            "End": ("cleaning" if run.get("ended_at") is None else run.get("end_state") or "")
                   + ("" if run.get("counted") else " (not counted)"),
        })
    return pd.DataFrame(rows, columns=["Start", "Cleaning (min)", "Area (m²)", "Start to end", "Battery", "End"])


def _printer_result_group(job: Dict[str, Any]) -> str:
    if job.get("ended_at") is None and job.get("result") is None:
        return "printing"
    return "finished" if job.get("result") == "finished" else "other"


def _hours_minutes(minutes: float) -> str:
    return f"{int(minutes) // 60}:{int(minutes) % 60:02d} h"


def build_printer_chart(jobs: List[Dict[str, Any]], days: int) -> go.Figure:
    """Jobs and printing hours per day (up to 31 days) or week, by how the job ended."""
    if not jobs:
        return go.Figure().add_annotation(
            text="No print jobs recorded yet. Jobs are recorded while the API runs.", showarrow=False)
    weekly = days == 0 or days > 31
    by_bucket: Dict[str, Dict[date, Dict[str, float]]] = {}
    for job in jobs:
        minutes = job.get("duration_minutes") or 0
        if minutes < PRINTER_MIN_JOB_MINUTES:
            continue
        day = (_local(job["started_at"]) - LAUNDRY_DAY_START).date()
        bucket = day - timedelta(days=day.weekday()) if weekly else day
        totals = by_bucket.setdefault(_printer_result_group(job), {}).setdefault(bucket, {"jobs": 0, "hours": 0.0})
        totals["jobs"] += 1
        totals["hours"] += minutes / 60
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.12, subplot_titles=["Jobs", "Hours"])
    for group in [g for g in PRINTER_COLORS if g in by_bucket]:
        buckets = sorted(by_bucket[group].items())
        name, color = PRINTER_RESULT_NAMES[group], PRINTER_COLORS[group]
        fig.add_trace(go.Bar(
            x=[b for b, _ in buckets], y=[t["jobs"] for _, t in buckets], name=name, legendgroup=group,
            marker_color=color, hovertemplate="%{y} jobs<extra>" + name + "</extra>",
        ), row=1, col=1)
        fig.add_trace(go.Bar(
            x=[b for b, _ in buckets], y=[round(t["hours"], 2) for _, t in buckets], name=name, legendgroup=group,
            marker_color=color, showlegend=False, hovertemplate="%{y:.1f} h<extra>" + name + "</extra>",
        ), row=2, col=1)
    fig.update_yaxes(title_text="jobs per week" if weekly else "jobs per day", rangemode="tozero",
                     dtick=1 if not weekly else None, row=1, col=1)
    fig.update_yaxes(title_text="hours", rangemode="tozero", row=2, col=1)
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_layout(
        barmode="stack", template="plotly_white", height=560, margin=dict(l=60, r=20, t=40, b=40),
        legend=dict(orientation="h", y=1.12), bargap=0.25,
    )
    return fig


def printer_table(jobs: List[Dict[str, Any]]) -> pd.DataFrame:
    """The jobs as a table, newest first."""
    rows = []
    for job in jobs:
        start = _local(job["started_at"])
        printing = job.get("ended_at") is None and job.get("result") is None
        filaments = ", ".join(
            " ".join(x for x in [f.get("name") or f.get("material"),
                                 f"(slot {f['slot']})" if f.get("slot") else "(external)"] if x)
            for f in job.get("filaments") or [])
        rows.append({
            "Start": start.strftime("%a %d.%m. %H:%M") + (" (est.)" if job.get("start_estimated") else ""),
            "Job": job.get("name") or "",
            "Duration": _hours_minutes(job["duration_minutes"]) if job.get("duration_minutes") is not None else "",
            "Layers": f"{job['layers_total']}" if job.get("layers_total") else "",
            "Filament": filaments,
            "Grams (est.)": f"{job['filament_g']:g}" if job.get("filament_g") is not None else "",
            "Result": f"printing, {job['percent']} %" if printing and job.get("percent") is not None
                      else "printing" if printing else job.get("result") or "",
        })
    return pd.DataFrame(rows, columns=["Start", "Job", "Duration", "Layers", "Filament", "Grams (est.)", "Result"])


# Tasks tab: periods of the date filter (see task_period_range) and the date the filter applies to
TASK_PERIODS = {
    "any": "Any time",
    "overdue": "Overdue (open, due date passed)",
    "until_today": "Today and earlier",
    "today": "Today",
    "tomorrow": "Tomorrow",
    "this_week": "This week",
    "next_7": "Next 7 days",
    "this_month": "This month",
    "last_7": "Last 7 days",
    "last_30": "Last 30 days",
    "custom": "Custom range",
}
TASK_DATE_FIELDS = {"planned_or_due": "Planned or due", "planned": "Planned", "due": "Due", "completed": "Completed"}
TASK_SORTS = {"auto": "Next date first", "planned": "Planned date", "due": "Due date",
              "completed": "Completed (newest first)", "created": "Newest first", "title": "Title"}
TASK_OVERDUE_COLOR = "#d03b3b"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Car tab
CAR_BATTERY_COLOR = "#1baf7a"
CAR_DISTANCE_COLOR = "#2a78d6"
CAR_CHARGED_COLOR = "#eda100"


VOICE_RECORDER_HTML = """
<div class="d-flex align-items-center gap-2 mb-2">
  <button type="button" id="vn_rec" class="btn btn-danger flex-grow-1">&#9679; Record</button>
  <button type="button" id="vn_stop" class="btn btn-dark flex-grow-1" style="display:none">&#9632; Stop and send</button>
  <span id="vn_time" class="font-monospace" style="display:none">0:00</span>
</div>
<div id="vn_msg" class="small mb-2"></div>
"""

# Records in the browser (needs the https:// address; the phone asks once for the microphone) and
# hands the recording to the hidden-in-plain-sight file input notes_audio, which uploads it like a
# chosen file. The name carries the start time, so the note is filed under it. The screen is kept
# on while recording: a phone that locks may pause the page and its connection.
VOICE_RECORDER_JS = """
(function () {
  const $ = id => document.getElementById(id);
  const rec = $('vn_rec'), stop = $('vn_stop'), time = $('vn_time'), msg = $('vn_msg');
  const say = (text, cls) => { msg.className = 'small mb-2 ' + (cls || 'text-muted'); msg.textContent = text; };
  if (!(window.isSecureContext && navigator.mediaDevices && window.MediaRecorder)) {
    rec.disabled = true;
    say('Recording here needs the https:// address of this website (the tailnet one); '
        + 'you can still choose a recording made with another app.');
    return;
  }
  let recorder = null, chunks = [], started = null, timer = null, lock = null;
  const pad = n => String(n).padStart(2, '0');
  const ui = on => {
    rec.style.display = on ? 'none' : ''; stop.style.display = on ? '' : 'none'; time.style.display = on ? '' : 'none';
  };
  rec.onclick = async () => {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio: true});
    } catch (e) {
      say('No microphone: ' + e.message, 'text-danger');
      return;
    }
    const type = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
      .find(t => MediaRecorder.isTypeSupported(t)) || '';
    recorder = new MediaRecorder(stream, type ? {mimeType: type} : {});
    chunks = []; started = new Date();
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      stream.getTracks().forEach(t => t.stop());
      clearInterval(timer); ui(false);
      if (lock) { lock.release().catch(() => {}); lock = null; }
      send();
    };
    recorder.start(1000);
    try { lock = await navigator.wakeLock.request('screen'); } catch (e) { lock = null; }
    ui(true); say('Recording ... press Stop when you are done.', 'text-danger');
    time.textContent = '0:00';
    timer = setInterval(() => {
      const s = Math.round((Date.now() - started) / 1000);
      time.textContent = Math.floor(s / 60) + ':' + pad(s % 60);
    }, 500);
  };
  stop.onclick = () => { if (recorder && recorder.state !== 'inactive') recorder.stop(); };
  // the server's answer (sent / not sent) replaces 'Sending ...'
  window.jQuery(document).on('shiny:value', e => {  // Shiny's events come through jQuery only
    if (e.name === 'notes_inbox_status' && msg.textContent.startsWith('Sending')) say('');
  });
  window.addEventListener('beforeunload', e => {
    if (recorder && recorder.state === 'recording') { e.preventDefault(); e.returnValue = ''; }
  });
  function send() {
    const mime = (recorder.mimeType || 'audio/webm').split(';')[0];
    const ext = mime.includes('ogg') ? 'ogg' : mime.includes('mp4') ? 'm4a' : 'webm';
    const d = started;
    const stamp = d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + '_'
      + pad(d.getHours()) + pad(d.getMinutes()) + pad(d.getSeconds());
    const file = new File(chunks, 'recording_' + stamp + '.' + ext, {type: mime});
    if (!(window.Shiny && Shiny.shinyapp && Shiny.shinyapp.isConnected())) {
      // the page lost ippolit: keep the recording on the phone instead of losing it
      const a = document.createElement('a');
      a.href = URL.createObjectURL(file); a.download = file.name; a.textContent = 'Save the recording';
      say('The connection to ippolit was lost, nothing was sent. ', 'text-danger');
      msg.appendChild(a);
      msg.appendChild(document.createTextNode(', reload the page and choose it below.'));
      return;
    }
    const input = $('notes_audio'), list = new DataTransfer();
    list.items.add(file);
    input.files = list.files;
    input.dispatchEvent(new Event('change', {bubbles: true}));
    say('Sending ' + Math.round(file.size / 1024) + ' KB ...');
  }
})();
"""


def click_js(input_id: str, value: Any) -> str:
    """JavaScript that sends value to input_id on every click. The value is wrapped in a new object
    each time: Shiny only reacts to a changed value, so clicking the same task twice would not."""
    return f"Shiny.setInputValue('{input_id}', {{value: {json.dumps(value)}, at: Date.now()}}, {{priority: 'event'}})"


def _set_initial_date_empty(tag: Any) -> None:
    """Make the <input> of a date input start empty (Shiny would show today for value=None)."""
    for child in getattr(tag, "children", []):
        if getattr(child, "name", None) == "input":
            child.attrs["data-initial-date"] = ""
        _set_initial_date_empty(child)


def optional_date(input_id: str, label: str, value: Optional[str] = None) -> ui.Tag:
    """A date input that may stay empty, with a small button that empties it again."""
    tag = ui.input_date(input_id, label, value=value or current_day(), weekstart=1)
    if not value:
        _set_initial_date_empty(tag)
    return ui.div(
        tag,
        ui.tags.button(
            "×", type="button", class_="btn btn-sm btn-link text-muted p-0",
            title="No date", style="position: absolute; right: 8px; top: 0; text-decoration: none;",
            onclick=click_js("date_clear", input_id),
        ),
        style="position: relative;",
    )


def task_period_range(period: str, today: date, custom: Optional[tuple] = None) -> tuple:
    """(start, end) of a period of TASK_PERIODS, both inclusive, None for open ends."""
    if period == "until_today":
        return None, today
    if period == "today":
        return today, today
    if period == "tomorrow":
        return today + timedelta(days=1), today + timedelta(days=1)
    if period == "this_week":
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if period == "next_7":
        return today, today + timedelta(days=6)
    if period == "this_month":
        first = today.replace(day=1)
        return first, (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if period == "last_7":
        return today - timedelta(days=6), today
    if period == "last_30":
        return today - timedelta(days=29), today
    if period == "custom" and custom:
        return custom[0], custom[1]
    return None, None


def short_day(d: date, today: date) -> str:
    """'today', 'tomorrow', 'yesterday', 'Fri 23.12.' (with the year if it is not this year)."""
    delta = (d - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta == -1:
        return "yesterday"
    text = f"{WEEKDAYS[d.weekday()]} {d.day:02d}.{d.month:02d}."
    return text + str(d.year) if d.year != today.year else text


def task_group(task: Dict[str, Any], today: date) -> str:
    """Heading a task is listed under in the default order."""
    if task.get("done"):
        return "Done"
    if task.get("overdue"):
        return "Overdue"
    dates = [date.fromisoformat(d) for d in (task.get("planned_date"), task.get("due_date")) if d]
    if not dates:
        return "No date"
    first = min(dates)
    if first <= today:
        return "Today"  # planned earlier and not done yet: still to do today
    if first == today + timedelta(days=1):
        return "Tomorrow"
    if first <= today + timedelta(days=6 - today.weekday()):
        return "This week"
    if first <= today + timedelta(days=13 - today.weekday()):
        return "Next week"
    return "Later"


def task_row(task: Dict[str, Any], colors: Dict[str, str], today: date) -> ui.Tag:
    """One task: done checkbox, title, tags, dates, the first line of the notes and an edit button."""
    task_id = int(task["id"])
    done = bool(task.get("done"))
    details = []
    if task.get("planned_date"):
        details.append(ui.span("Planned " + short_day(date.fromisoformat(task["planned_date"]), today)))
    if task.get("due_date"):
        due = date.fromisoformat(task["due_date"])
        text = "Due " + short_day(due, today)
        if task.get("overdue"):
            days = (today - due).days
            details.append(ui.span(f"{text} ({days} day{'s' if days != 1 else ''} overdue)",
                                   style=f"color: {TASK_OVERDUE_COLOR}; font-weight: 600;"))
        else:
            details.append(ui.span(text))
    if done:
        details.append(ui.span("Done " + short_day(date.fromisoformat(task["completed_date"]), today)))
    separated = []
    for part in details:
        if separated:
            separated.append(" · ")
        separated.append(part)
    notes = (task.get("notes") or "").strip().splitlines()
    tags = [
        ui.tags.span(
            name, class_="badge rounded-pill me-1",
            style=f"background-color: {colors.get(name, KOVAAKS_OTHER_COLOR)}; cursor: pointer;",
            title=f"Show only '{name}'",
            onclick=click_js("task_tag_click", name),
        )
        for name in task.get("tags", [])
    ]
    return ui.div(
        ui.tags.input(
            type="checkbox", class_="form-check-input mt-1 flex-shrink-0", checked="checked" if done else None,
            title="Mark open again" if done else "Mark done",
            onclick=click_js("task_toggle", task_id),
            style="width: 1.3em; height: 1.3em; cursor: pointer;",
        ),
        ui.div(
            ui.div(
                ui.tags.span(task["title"], class_="me-2",
                             style="text-decoration: line-through; color: #888;" if done else "font-weight: 500;"),
                *tags,
            ),
            ui.div(*separated, class_="small text-muted") if separated else None,
            ui.div(notes[0] + (" …" if len(notes) > 1 else ""), class_="small text-secondary text-truncate",
                   style="max-width: 60ch;") if notes else None,
            class_="flex-grow-1",
        ),
        ui.tags.button(
            "Edit", class_="btn btn-sm btn-outline-secondary flex-shrink-0",
            onclick=click_js("task_edit", task_id),
        ),
        class_="d-flex align-items-start gap-2 py-2 border-bottom",
    )


# Food tab
FOOD_PERIODS = {"today": "Today", "last_7": "Last 7 days", "last_30": "Last 30 days",
                "this_month": "This month", "any": "Any time", "custom": "Custom range"}
FOOD_FREE = "free"  # the "Other (free text)" choice of the food select


def food_today() -> date:
    """The food day: like a weighing, something eaten before 04:00 counts for the previous day."""
    return current_day()


# Headings of the food groups in the Log food card, in this order (see food_group)
FOOD_GROUPS = ["Meals", "Huel", "Drinks"]


def food_group(item: Dict[str, Any]) -> int:
    """Index in FOOD_GROUPS: meals (no drink), Huel (a drink that is a meal: 100 kcal or more), other drinks."""
    if not item.get("fluid_ml"):
        return 0
    return 1 if (item.get("kcal_per_unit") or 0) >= 100 else 2


def by_food_group(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Meals, then Huel, then drinks; within a group in the order given."""
    return sorted(items, key=food_group)


def food_choices(items: List[Dict[str, Any]]) -> Dict[str, str]:
    """Whole meals, then the parts of meals (ingredients), then Huel, then drinks."""
    ordered = sorted(items, key=lambda i: (food_group(i), bool(i.get("part_of"))))
    return {**{str(i["id"]): i["name"] for i in ordered}, FOOD_FREE: "Other (free text)"}


def plural(unit: str, amount: float) -> str:
    if amount == 1 or unit.endswith("s"):
        return unit
    return unit + ("es" if unit.endswith(("o", "ch", "sh", "x")) else "s")


def food_amount(entry: Dict[str, Any]) -> str:
    amount = entry.get("amount") or 1
    unit = entry.get("unit") or "portion"
    if amount == 1 and unit == "portion":
        return ""
    return f"{amount:g} {plural(unit, amount)}"


def part_label(part: Dict[str, Any]) -> str:
    """'Potatoes (air fryer)' or '2 × Potatoes (air fryer)'."""
    a = part.get("amount") or 1
    return part["name"] if a == 1 else f"{a:g} × {part['name']}"


def food_entry_row(entry: Dict[str, Any]) -> ui.Tag:
    """One eaten entry: time, food, amount, kcal if known, notes and an edit button."""
    extra = [x for x in (food_amount(entry),
                         f"{entry['kcal']:g} kcal" if entry.get("kcal") is not None else "",
                         f"{entry['protein_g']:g} g protein" if entry.get("protein_g") is not None else "",
                         f"+{entry['caffeine_mg']:g} mg caffeine" if entry.get("caffeine_mg") else "",
                         f"{entry['fluid_ml']:g} ml" if entry.get("fluid_ml") else "") if x]
    return ui.div(
        ui.span(entry.get("time") or "--:--", class_="text-muted font-monospace flex-shrink-0", style="width: 3.2em;"),
        ui.div(
            ui.div(
                ui.span(entry["name"], class_="me-2", style="font-weight: 500;"),
                ui.span("free text", class_="badge rounded-pill text-bg-light border") if entry.get("item_id") is None else None,
            ),
            ui.div(" · ".join(extra), class_="small text-muted") if extra else None,
            ui.div(entry["notes"], class_="small text-secondary") if entry.get("notes") else None,
            class_="flex-grow-1",
        ),
        ui.tags.button("Edit", class_="btn btn-sm btn-outline-secondary flex-shrink-0",
                       onclick=click_js("food_entry_edit", int(entry["id"]))),
        class_="d-flex align-items-start gap-2 py-2 border-bottom",
    )


# Symptoms tab
SYM_SEVERITY = {"": "not rated", **{str(i): f"{i}" + {1: " (barely)", 5: " (medium)", 10: " (worst)"}.get(i, "")
                                    for i in range(1, 11)}}


def sym_duration(minutes: Optional[int]) -> str:
    if minutes is None:
        return ""
    h, m = divmod(minutes, 60)
    if h >= 48:
        return f"{h / 24:.1f} days"
    return f"{h} h {m:02d} min" if h else f"{m} min"


def sym_span(entry: Dict[str, Any], today: date) -> str:
    """'14:00-17:30', '23:00-Tue 01:15', 'since 14:00', 'until Fri 20.12.' ..."""
    start = entry.get("time") or "--:--"
    if entry.get("ongoing"):
        return f"since {start}" if entry.get("time") else "going on"
    end_day = date.fromisoformat(entry["end_day"])
    end = entry.get("end_time") or ""
    if end_day != date.fromisoformat(entry["day"]):
        end = f"{WEEKDAYS[end_day.weekday()]} {end_day.day:02d}.{end_day.month:02d}." + (f" {end}" if end else "")
    return f"{start}–{end}" if end else start


def sym_entry_row(entry: Dict[str, Any], today: date) -> ui.Tag:
    """One symptom: start-end, name, severity, duration, notes; edit (and 'Ended now' while ongoing)."""
    sev = entry.get("severity")
    extra = [x for x in (f"severity {sev}/10" if sev else "", sym_duration(entry.get("duration_min"))) if x]
    buttons = [ui.tags.button("Edit", class_="btn btn-sm btn-outline-secondary",
                              onclick=click_js("sym_entry_edit", int(entry["id"])))]
    if entry.get("ongoing"):
        buttons.insert(0, ui.tags.button("Ended now", class_="btn btn-sm btn-outline-success",
                                         onclick=click_js("sym_end_now", int(entry["id"]))))
    return ui.div(
        ui.span(sym_span(entry, today), class_="text-muted font-monospace flex-shrink-0 small",
                style="width: 8.5em; padding-top: 0.15em;"),
        ui.div(
            ui.div(
                ui.span(entry["name"], class_="me-2", style="font-weight: 500;"),
                ui.span("ongoing", class_="badge rounded-pill text-bg-warning") if entry.get("ongoing") else None,
            ),
            ui.div(" · ".join(extra), class_="small text-muted") if extra else None,
            ui.div(entry["notes"], class_="small text-secondary") if entry.get("notes") else None,
            class_="flex-grow-1",
        ),
        ui.div(*buttons, class_="d-flex gap-1 flex-shrink-0"),
        class_="d-flex align-items-start gap-2 py-2 border-bottom",
    )


def car_day(utc_text: str) -> date:
    """Local day of an API time, starting at 04:00 like the daily car values."""
    return day_of(_local(utc_text))


def build_car_chart(readings: List[Dict[str, Any]], distance: Dict[date, float], charged: Dict[date, bool],
                    start: date, end: date) -> go.Figure:
    """Battery level as the car reported it, and km per day with the days it charged."""
    if not readings and not distance:
        return go.Figure().add_annotation(text="No car data in this timeframe", showarrow=False)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1, row_heights=[0.55, 0.45],
                        subplot_titles=["Battery level", "Distance per day"])
    points = [(r["reported_at"] or r["polled_at"], r) for r in readings if r.get("state_of_charge") is not None]
    points.sort(key=lambda p: p[0])
    if points:
        fig.add_trace(go.Scatter(
            x=[_local(t) for t, _ in points], y=[r["state_of_charge"] for _, r in points],
            mode="lines+markers", line=dict(color=CAR_BATTERY_COLOR, shape="hv"), marker=dict(size=4),
            name="Battery", customdata=[r.get("plugin") or "" for _, r in points],
            hovertemplate="%{y:.0f} %<br>%{x|%a %d.%m. %H:%M}<br>%{customdata}<extra></extra>",
        ), row=1, col=1)
        charging = [(t, r) for t, r in points if r.get("charging")]
        if charging:
            fig.add_trace(go.Scatter(
                x=[_local(t) for t, _ in charging], y=[r["state_of_charge"] for _, r in charging],
                mode="markers", marker=dict(color=CAR_CHARGED_COLOR, size=9, symbol="triangle-up"),
                name="Charging", hovertemplate="charging, %{y:.0f} %<extra></extra>",
            ), row=1, col=1)
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    fig.add_trace(go.Bar(
        x=days, y=[distance.get(d) for d in days], name="km", marker_color=CAR_DISTANCE_COLOR,
        hovertemplate="%{x|%a %d.%m.}: %{y:.0f} km<extra></extra>",
    ), row=2, col=1)
    charged_days = [d for d in days if charged.get(d)]
    if charged_days:
        top = max([v for v in distance.values() if v] or [1])
        fig.add_trace(go.Scatter(
            x=charged_days, y=[top * 1.1] * len(charged_days), mode="markers", name="Charged that day",
            marker=dict(color=CAR_CHARGED_COLOR, size=10, symbol="diamond"),
            hovertemplate="%{x|%a %d.%m.}: charged<extra></extra>",
        ), row=2, col=1)
    fig.update_yaxes(title_text="%", range=[0, 105], row=1, col=1)
    fig.update_yaxes(title_text="km", rangemode="tozero", row=2, col=1)
    fig.update_xaxes(tickformat="%d.%m.")
    fig.update_layout(template="plotly_white", height=600, margin=dict(l=60, r=20, t=40, b=40),
                      legend=dict(orientation="h", y=1.1), bargap=0.25)
    return fig


def car_trips_table_frame(trips: List[Dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for trip in trips:
        start = _local(trip["started_at"])
        minutes = (trip.get("duration_s") or 0) / 60
        km = trip.get("distance_km")
        rows.append({
            "Start": start.strftime("%a %d.%m.%Y %H:%M"),
            "Duration": f"{int(minutes) // 60}:{int(minutes) % 60:02d} h" if trip.get("duration_s") else "",
            "km": f"{km:.1f}" if km is not None else "",
            "Avg km/h": f"{km / (minutes / 60):.0f}" if km and minutes else "",
        })
    return pd.DataFrame(rows, columns=["Start", "Duration", "km", "Avg km/h"])


# UI Definition
app_ui = ui.page_navbar(
    ui.nav_panel(
        "Daily Tracker",
        ui.layout_columns(
            ui.card(
                ui.card_header("Controls"),
                ui.h3("Daily Data Entry"),
                ui.input_date(
                    "selected_date",
                    "Select Date:",
                    value=current_day(),
                    min=date(2020, 1, 1),
                    max=date(2030, 12, 31)
                ),
                ui.hr(),
                ui.output_ui("tasks_ui"),  # each yes/no row ends with its own rule; empty: nothing at all
                ui.input_action_button(
                    "refresh_data",
                    "Refresh Data",
                    class_="btn-primary"
                ),
                ui.hr(),
                ui.input_action_button(
                    "save_all",
                    "Save All Changes",
                    class_="btn-success"
                ),
                ui.hr(),
                ui.input_action_button(
                    "import_ultrahuman",
                    "Import Ultrahuman Health Data",
                    class_="btn-info"
                ),
                ui.hr(),
                ui.input_action_button(
                    "bulk_import_ultrahuman",
                    "Bulk Import All Dates",
                    class_="btn-warning"
                ),
                ui.hr(),
                ui.input_action_button(
                    "delete_day",
                    "Delete Current Day",
                    class_="btn-danger"
                ),
                ui.br(),
                ui.br(),
                ui.output_text_verbatim("delete_day_status"),
                ui.output_text_verbatim("ultrahuman_status"),
                ui.br(),
                ui.output_text_verbatim("bulk_import_status"),
                ui.br(),
                ui.output_text_verbatim("save_status")
            ),
            ui.card(
                ui.card_header("Daily Data Entries"),
                ui.output_ui("date_display"),
                ui.br(),
                ui.output_ui("data_entries_ui")
            ),
            col_widths=[4, 8]
        )
    ),
    ui.nav_panel(
        "Tasks",
        ui.layout_columns(
            ui.div(
                ui.card(
                    ui.card_header("New task"),
                    ui.output_ui("task_form"),
                    ui.input_action_button("task_add", "Add task", class_="btn-primary"),
                    ui.output_text("task_add_status"),
                ),
                ui.card(
                    ui.card_header("Filter"),
                    ui.input_radio_buttons("task_status", None, {"open": "Open", "done": "Done", "all": "All"},
                                           selected="open", inline=True),
                    ui.input_text("task_search", None, placeholder="Search title and notes"),
                    ui.input_selectize("task_filter_tags", "Tags:", choices=[], multiple=True,
                                       options={"placeholder": "all tags", "plugins": ["remove_button"]}),
                    ui.input_radio_buttons("task_tag_mode", None,
                                           {"any": "any of them", "all": "all of them"}, inline=True),
                    ui.input_checkbox("task_untagged", "Tasks without a tag", value=False),
                    ui.hr(),
                    ui.input_select("task_period", "When:", choices=TASK_PERIODS, selected="any"),
                    ui.panel_conditional(
                        "input.task_period !== 'any' && input.task_period !== 'overdue'",
                        ui.input_select("task_date_field", "Date:", choices=TASK_DATE_FIELDS),
                        ui.input_checkbox("task_without_date", "Also tasks without this date", value=False),
                    ),
                    ui.panel_conditional(
                        "input.task_period === 'custom'",
                        ui.input_date_range("task_range", None, start=current_day(),
                                            end=current_day() + timedelta(days=30), weekstart=1),
                    ),
                    ui.hr(),
                    ui.input_select("task_sort", "Order:", choices=TASK_SORTS, selected="auto"),
                    ui.input_action_link("task_filter_reset", "Reset filter"),
                ),
                ui.card(
                    ui.card_header("Tags"),
                    ui.output_ui("task_tag_overview"),
                    ui.layout_columns(
                        ui.input_text("task_new_tag", None, placeholder="new tag"),
                        ui.input_action_button("task_tag_add", "Add", class_="btn-outline-primary"),
                        col_widths=[8, 4],
                    ),
                    ui.layout_columns(
                        ui.input_select("task_tag_delete_name", None, choices=[]),
                        ui.input_action_button("task_tag_delete", "Delete", class_="btn-outline-danger"),
                        col_widths=[8, 4],
                    ),
                    ui.output_text("task_tag_status"),
                ),
            ),
            ui.card(
                ui.card_header(ui.output_text("task_list_title", inline=True)),
                ui.output_ui("task_list"),
            ),
            col_widths=[4, 8],
        ),
    ),
    ui.nav_panel(
        "Food",
        ui.layout_columns(
            ui.div(
                ui.output_ui("food_plan"),
                ui.card(
                    ui.card_header("Log food"),
                    ui.card_body(  # not fillable: the inputs keep their height instead of stretching
                    ui.p("One tap logs one portion now:", class_="small text-muted mb-1"),
                    ui.output_ui("food_quick_buttons"),
                    ui.output_ui("food_quick_status"),
                    ui.hr(),
                    ui.input_select("food_item", "Food:", choices={FOOD_FREE: "Other (free text)"}, width="100%"),
                    ui.panel_conditional(
                        f"input.food_item === '{FOOD_FREE}'",
                        ui.input_text("food_free_text", None, placeholder="What did you eat?", width="100%"),
                    ),
                    ui.layout_columns(
                        ui.input_numeric("food_amount", "Amount:", value=1, min=0.25, max=50, step=0.5),
                        ui.input_text("food_time", "Time:", placeholder="now"),
                        col_widths=[6, 6],
                    ),
                    ui.input_date("food_day", "Day:", value=current_day(), weekstart=1),
                    ui.input_text("food_notes", None, placeholder="Notes (optional)", width="100%"),
                    ui.input_action_button("food_log", "Log", class_="btn-primary"),
                    ui.output_text("food_log_status"),
                    fillable=False,
                    ),
                ),
            ),
            ui.card(
                ui.card_header(ui.output_text("food_list_title", inline=True)),
                ui.card_body(  # not fillable: the list starts right below the filters
                ui.layout_columns(
                    ui.input_select("food_period", None, choices=FOOD_PERIODS, selected="last_7"),
                    ui.input_select("food_filter_item", None, choices={"": "all foods"}),
                    ui.input_text("food_search", None, placeholder="Search"),
                    col_widths=[4, 4, 4],
                ),
                ui.panel_conditional(
                    "input.food_period === 'custom'",
                    ui.input_date_range("food_range", None, start=current_day() - timedelta(days=30),
                                        end=current_day(), weekstart=1),
                ),
                ui.output_ui("food_entry_list"),
                fillable=False,
                ),
            ),
            # The food list goes full width under both, so it stays short and is easy to reach
            ui.card(
                ui.card_header("Foods"),
                ui.card_body(
                    ui.output_ui("food_item_list"),
                    ui.input_action_button("food_item_new", "Add food", class_="btn-outline-primary w-100"),
                    fillable=False,
                ),
            ),
            col_widths=[4, 8, 12],
            class_="food-layout",
        ),
        # Narrow screens (phone) stack the columns: show what was eaten first, at a limited height
        # so the logging buttons stay close below it.
        ui.tags.style("""
            @media (max-width: 575.98px) {
                .food-layout > .bslib-grid-item:nth-child(2) { order: -1; }
                #food_entry_list { max-height: 45vh; overflow-y: auto; }
            }
        """),
    ),
    ui.nav_panel(
        "Symptoms",
        ui.layout_columns(
            ui.card(
                ui.card_header("Log symptom"),
                ui.card_body(  # not fillable: the inputs keep their height instead of stretching
                    ui.input_text("sym_name", "Symptom:", placeholder="e.g. headache, nausea", width="100%"),
                    ui.output_ui("sym_name_buttons"),
                    ui.input_select("sym_severity", "Severity (1-10):", choices=SYM_SEVERITY, width="100%"),
                    ui.input_date("sym_day", "Start day:", value=date.today(), weekstart=1),
                    ui.layout_columns(
                        ui.input_text("sym_time", "Start:", placeholder="now"),
                        ui.input_text("sym_end_time", "End:", placeholder="still going on"),
                        col_widths=[6, 6],
                    ),
                    ui.p("Times as HH:MM. An end before the start counts for the next day; "
                         "leave the end empty while it goes on.", class_="small text-muted"),
                    ui.input_text("sym_notes", None, placeholder="Notes (optional)", width="100%"),
                    ui.input_action_button("sym_log", "Log", class_="btn-primary"),
                    ui.output_text("sym_log_status"),
                    fillable=False,
                ),
            ),
            ui.card(
                ui.card_header(ui.output_text("sym_list_title", inline=True)),
                ui.card_body(  # not fillable: the list starts right below the filters
                    ui.layout_columns(
                        ui.input_select("sym_period", None, choices=FOOD_PERIODS, selected="last_30"),
                        ui.input_select("sym_filter_name", None, choices={"": "all symptoms"}),
                        ui.input_text("sym_search", None, placeholder="Search"),
                        col_widths=[4, 4, 4],
                    ),
                    ui.panel_conditional(
                        "input.sym_period === 'custom'",
                        ui.input_date_range("sym_range", None, start=date.today() - timedelta(days=30),
                                            end=date.today(), weekstart=1),
                    ),
                    ui.output_ui("sym_entry_list"),
                    fillable=False,
                ),
            ),
            col_widths=[4, 8],
            class_="sym-layout",
        ),
        ui.tags.style("""
            @media (max-width: 575.98px) {
                .sym-layout > .bslib-grid-item:nth-child(2) { order: -1; }
                #sym_entry_list { max-height: 45vh; overflow-y: auto; }
            }
        """),
    ),
    ui.nav_panel(
        "Sleep",
        ui.layout_columns(
            ui.card(
                ui.card_header("Last night"),
                ui.output_ui("sleep_last_night"),
                ui.hr(),
                ui.input_select(
                    "sleep_timeframe", "Timeframe:",
                    choices={"14": "Last 14 nights", "30": "Last 30 nights",
                             "90": "Last 90 nights", "365": "Last year"},
                    selected="30",
                ),
                ui.p(
                    "From the Google Health sync (Fitbit / Pixel Watch); a night counts for "
                    "the day you woke up. Nothing here is edited by hand.",
                    class_="text-muted small",
                ),
            ),
            ui.card(
                ui.card_header("Nights"),
                output_widget("sleep_chart"),
                ui.output_data_frame("sleep_nights_table"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Charts",
        ui.layout_columns(
            ui.card(
                ui.card_header("Chart Settings"),
                ui.output_ui("chart_metric_select"),
                ui.input_select(
                    "chart_timeframe",
                    "Timeframe:",
                    choices={
                        "7": "Last 7 days",
                        "30": "Last 30 days",
                        "90": "Last 90 days",
                        "180": "Last 6 months",
                        "365": "Last year",
                        "0": "All data",
                    },
                    selected="30",
                ),
                ui.hr(),
                ui.input_numeric(
                    "rolling_avg_window",
                    "Rolling Avg. Window (0 = off):",
                    value=0,
                    min=0,
                    step=1,
                ),
                ui.hr(),
                ui.input_action_button("plot_chart", "Plot", class_="btn-primary"),
            ),
            ui.card(
                ui.card_header("Chart"),
                output_widget("metric_chart"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Timeseries",
        ui.layout_columns(
            ui.card(
                ui.card_header("Timeseries Settings"),
                ui.card_body(  # not fillable: stretched, the signal list ran into its "Signals:" label
                ui.output_ui("air_series_select"),
                ui.input_select(
                    "air_timeframe",
                    "Timeframe:",
                    choices={
                        "1": "Last hour",
                        "6": "Last 6 hours",
                        "24": "Last 24 hours",
                        "72": "Last 3 days",
                        "168": "Last 7 days",
                        "720": "Last 30 days",
                        "2160": "Last 90 days",
                        "8760": "Last year",
                    },
                    selected="24",
                ),
                ui.input_checkbox("air_doors", "Mark when doors were open", value=True),
                ui.hr(),
                ui.input_action_button("plot_air", "Plot", class_="btn-primary"),
                fillable=False,
                ),
            ),
            ui.card(
                ui.card_header("Timeseries"),
                output_widget("air_chart"),
            ),
            col_widths=[3, 9],
        ),
        ui.layout_columns(
            ui.card(
                ui.card_header("Caffeine Model"),
                ui.input_date("caf_start", "From:", value=current_day() - timedelta(days=2)),
                ui.input_date("caf_end", "To:", value=current_day()),
                ui.input_numeric("caf_half_life", "Half-life (hours):", value=4.5,
                                 min=1.0, max=12.0, step=0.5),
                ui.help_text("Caffeine leaves the body at very different speeds. 4.5 h is the "
                             "average of healthy adults; between people it is 1.5 to 9.5 h. Yours "
                             "is not measured, so the shaded band shows the level for 3 h (fast) "
                             "to 8 h (slow): the real level is most likely inside it."),
                ui.hr(),
                ui.input_action_button("plot_caffeine", "Plot", class_="btn-primary"),
            ),
            ui.card(
                ui.card_header("Caffeine in the blood"),
                output_widget("caffeine_chart"),
                ui.output_ui("caffeine_note"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "KovaaK's",
        ui.output_ui("kovaaks_focus"),
        ui.tags.details(
            ui.tags.summary("New coaching goal", class_="text-muted small mb-2"),
            ui.card(
                ui.layout_columns(
                    ui.output_ui("kovaaks_goal_scenario_select"),
                    ui.input_text("kovaaks_goal_cue", "Cue:", placeholder="e.g. Get in front, let it touch, click",
                                  width="100%"),
                    ui.input_date("kovaaks_goal_start", "First day:"),
                    col_widths=[4, 5, 3],
                ),
                ui.layout_columns(
                    ui.input_numeric("kovaaks_goal_t_score", "Target score:", None, min=0),
                    ui.input_numeric("kovaaks_goal_t_acc", "Target accuracy %:", None, min=0, max=100),
                    ui.input_numeric("kovaaks_goal_t_kills", "Target kills (at least):", None, min=0),
                    ui.input_numeric("kovaaks_goal_b_score", "Start: score", None, min=0),
                    ui.input_numeric("kovaaks_goal_b_acc", "Start: accuracy %", None, min=0, max=100),
                    ui.input_numeric("kovaaks_goal_b_kills", "Start: kills", None, min=0),
                    col_widths=[2, 2, 2, 2, 2, 2],
                ),
                ui.div(
                    ui.input_action_button("kovaaks_goal_save", "Save goal", class_="btn-primary me-2"),
                    ui.span("Empty start values are measured from the last three days with 3+ runs before "
                            "the first day.", class_="text-muted small"),
                ),
                ui.output_ui("kovaaks_goal_message"),
            ),
        ),
        ui.layout_columns(
            ui.card(
                ui.card_header("KovaaK's Runs"),
                ui.input_file(
                    "kovaaks_files", "Stats folder:", multiple=True,
                    button_label="Choose folder...", placeholder="no folder chosen",
                ),
                # Let the file dialog pick a whole folder instead of single files
                ui.tags.script(
                    "document.getElementById('kovaaks_files').setAttribute('webkitdirectory', '');"
                ),
                ui.p(
                    "The stats folder of KovaaK's, usually ",
                    ui.code(r"C:\Program Files (x86)\Steam\steamapps\common\FPSAimTrainer\FPSAimTrainer\stats"),
                    ". Only runs not imported before are added.",
                    class_="text-muted small",
                ),
                ui.output_text("kovaaks_status"),
                ui.hr(),
                ui.input_radio_buttons(
                    "kovaaks_show", "Show:",
                    {"chosen": "Chosen challenges", "tracking": "All tracking", "flick": "All flick"},
                ),
                ui.panel_conditional(
                    "input.kovaaks_show === 'chosen'",
                    ui.output_ui("kovaaks_scenario_select"),
                ),
            ),
            ui.card(
                ui.card_header("Score and accuracy per try"),
                output_widget("kovaaks_chart"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Viscose S2",
        ui.layout_columns(
            ui.card(
                ui.card_header("Viscose Benchmarks S2 (Easier)"),
                ui.input_file(
                    "viscose_files", "Stats folder:", multiple=True,
                    button_label="Choose folder...", placeholder="no folder chosen",
                ),
                ui.tags.script(
                    "document.getElementById('viscose_files').setAttribute('webkitdirectory', '');"
                ),
                ui.p(
                    "The same stats folder as in the KovaaK's tab; all new runs are imported.",
                    class_="text-muted small",
                ),
                ui.output_text("viscose_status"),
                ui.hr(),
                ui.input_radio_buttons(
                    "viscose_value", "Show:",
                    {"relative": "Score in % of your best", "score": "Score"},
                ),
                ui.output_ui("viscose_scenario_select"),
            ),
            ui.layout_columns(
                ui.card(
                    ui.card_header("Per subcategory"),
                    ui.input_radio_buttons(
                        "viscose_radar", None,
                        {"best": "Best", "last": "Best and last run"},
                        inline=True,
                    ),
                    output_widget("viscose_radar_chart"),
                    ui.p(
                        "Benchmark's scale: each of its 9 score targets is an equal step, "
                        "0 % = no score, 100 % = the highest target. Each axis is the average "
                        "of its scenarios; unplayed ones count as 0.",
                        class_="text-muted small",
                    ),
                ),
                ui.card(
                    ui.card_header("Average per day (all runs, in % of the best of each scenario)"),
                    output_widget("viscose_days_chart"),
                ),
                ui.card(
                    ui.card_header("Chosen scenarios over time"),
                    output_widget("viscose_chart"),
                ),
                ui.card(
                    ui.card_header("All scenarios"),
                    output_widget("viscose_grid"),
                ),
                ui.card(
                    ui.card_header("Overview"),
                    ui.output_data_frame("viscose_overview"),
                ),
                col_widths=[6, 6, 12, 12, 12],
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Laundry",
        ui.layout_columns(
            ui.card(
                ui.card_header("Machines"),
                ui.output_ui("laundry_devices"),
                ui.hr(),
                ui.input_select(
                    "laundry_timeframe", "Timeframe:",
                    choices={"30": "Last 30 days", "90": "Last 90 days", "365": "Last year", "0": "All runs"},
                    selected="90",
                ),
                ui.p(
                    "Runs are recorded live from the Miele cloud while the API runs; "
                    "the machines don't keep a history themselves.",
                    class_="text-muted small",
                ),
            ),
            ui.card(
                ui.card_header("Runs"),
                output_widget("laundry_chart"),
                ui.output_data_frame("laundry_runs_table"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "3D printer",
        ui.layout_columns(
            ui.card(
                ui.card_header("Printer"),
                ui.output_ui("printer_status"),
                ui.hr(),
                ui.input_select(
                    "printer_timeframe", "Timeframe:",
                    choices={"30": "Last 30 days", "90": "Last 90 days", "365": "Last year", "0": "All jobs"},
                    selected="90",
                ),
                ui.p(
                    "Jobs are recorded live from the printer over the local network while the API runs; "
                    "grams are an estimate from what the printer says is left on each spool "
                    "(whole percent, so steps of 10 g for a 1 kg spool).",
                    class_="text-muted small",
                ),
            ),
            ui.card(
                ui.card_header("Print jobs"),
                output_widget("printer_chart"),
                ui.output_data_frame("printer_jobs_table"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Doors",
        ui.layout_columns(
            ui.card(
                ui.card_header("Doors"),
                ui.output_ui("doors_status"),
                ui.hr(),
                ui.input_select(
                    "doors_timeframe", "Timeframe:",
                    choices={"1": "Last 24 hours", "7": "Last 7 days", "30": "Last 30 days", "90": "Last 90 days",
                             "365": "Last year"},
                    selected="7",
                ),
                ui.p(
                    "Zigbee contact sensors, read from Zigbee2MQTT while the API runs. A sensor only says open or "
                    "closed: a tilted door counts as open. \u201cSeen late\u201d: learned after a restart, the time "
                    "is when the sensor last reported. Pair or rename sensors at http://localhost:8081 on the PC; "
                    "renaming keeps the history. The open times are also marked in the Timeseries tab.",
                    class_="text-muted small",
                ),
            ),
            ui.div(
                ui.card(
                    ui.card_header("Openings"),
                    output_widget("doors_chart"),
                    ui.output_data_frame("doors_table_out"),
                ),
                ui.output_ui("presence_cards"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Vacuum",
        ui.layout_columns(
            ui.card(
                ui.card_header("Robot"),
                ui.output_ui("vacuum_status"),
                ui.hr(),
                ui.input_select(
                    "vacuum_timeframe", "Timeframe:",
                    choices={"30": "Last 30 days", "90": "Last 90 days", "365": "Last year", "0": "All runs"},
                    selected="90",
                ),
                ui.p(
                    "Runs are recorded live from the MOVAhome cloud while the API runs; "
                    "minutes and area are the robot's own figures. This page only reads the robot.",
                    class_="text-muted small",
                ),
            ),
            ui.card(
                ui.card_header("Cleaning runs"),
                output_widget("vacuum_chart"),
                ui.output_data_frame("vacuum_runs_table"),
            ),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Notes",
        ui.layout_columns(
            ui.div(
                ui.card(
                    ui.card_header("New voice note"),
                    ui.HTML(VOICE_RECORDER_HTML),
                    ui.input_text("notes_audio_name", None, placeholder="Name (optional)", width="100%"),
                    ui.input_file("notes_audio", None, accept=["audio/*"], width="100%",
                                  button_label="Choose a recording...", placeholder="or one from another app"),
                    ui.output_ui("notes_inbox_status"),
                    ui.p(
                        "The recording goes to the dictate tool on the PC, which transcribes it and writes the "
                        "tidied text and summary; the note then shows up in the list, a minute or two for a "
                        "short one. Keep this page open until it says sent.",
                        class_="text-muted small mb-0",
                    ),
                    ui.tags.script(VOICE_RECORDER_JS),
                ),
                ui.card(
                    ui.card_header("Dictated notes"),
                    ui.input_text("notes_search", "Search:", placeholder="word in a note"),
                    ui.input_select(
                        "notes_timeframe", "Timeframe:",
                        choices={"7": "Last 7 days", "30": "Last 30 days", "365": "Last year", "0": "All notes"},
                        selected="30",
                    ),
                    ui.output_ui("notes_count"),
                    ui.tags.hr(),
                    ui.output_ui("notes_picked"),
                    ui.input_text("notes_merge_title", None, placeholder="Title (optional; else the model writes one)"),
                    ui.input_task_button("notes_merge", "Merge selected", label_busy="Merging ...",
                                         class_="btn-primary w-100"),
                    ui.output_ui("notes_merge_status"),
                    ui.p(
                        "Merging: tick two or more notes. The local language model writes one summary for "
                        "them all; the merged note keeps the original texts and transcripts, and the notes "
                        "themselves are hidden until you press Undo merge on it.",
                        class_="text-muted small mt-2",
                    ),
                    ui.p(
                        "Notes come from the dictate tool on this PC: it sends the summary, the tidied text "
                        "and the raw transcript after each recording (dictate sync sends older ones). "
                        "The audio stays in the tool's folder.",
                        class_="text-muted small",
                    ),
                ),
            ),
            ui.output_ui("notes_list"),
            col_widths=[3, 9],
        ),
    ),
    ui.nav_panel(
        "Car",
        ui.layout_columns(
            ui.card(
                ui.card_header("Car"),
                ui.output_ui("car_status"),
                ui.hr(),
                ui.input_select(
                    "car_timeframe", "Timeframe:",
                    choices={"7": "Last 7 days", "30": "Last 30 days", "90": "Last 90 days",
                             "365": "Last year", "0": "All data"},
                    selected="30",
                ),
                ui.p(
                    "Polled every hour from the Pleos API. The car only reports by itself "
                    "(e.g. after a drive), so the battery level can be hours old. "
                    "Distance and charged days are the daily values (a day starts at 04:00).",
                    class_="text-muted small",
                ),
            ),
            ui.div(
                ui.card(
                    ui.card_header("Battery and distance"),
                    output_widget("car_chart"),
                ),
                ui.card(
                    ui.card_header(ui.output_text("car_trips_title", inline=True)),
                    ui.output_data_frame("car_trips_table"),
                ),
            ),
            col_widths=[3, 9],
        ),
    ),
    title="Ippolit Daily Tracker",
    id="navbar"
)


def server(input: Inputs, output: Outputs, session: Session):
    """Server logic for the Shiny app."""
    
    # Reactive values to store data
    data_types = reactive.value([])
    daily_data = reactive.value({})
    save_message = reactive.value("")
    ultrahuman_message = reactive.value("")
    bulk_import_message = reactive.value("")
    delete_day_message = reactive.value("")
    chart_data_types = reactive.value([])
    
    @reactive.effect
    def load_data_types():
        """Load available data types when app starts or refresh is clicked."""
        input.refresh_data()  # reactive dependency: re-run when refresh is clicked
        try:
            types = [dt for dt in api.get_data_types() if dt.get("name") not in HIDDEN_DATA_TYPES]
            data_types.set([dt for dt in types if not dt.get("name", "").endswith(CHART_ONLY_SUFFIX)
                            and dt.get("name") not in OWN_TAB_DATA_TYPES])
            chart_data_types.set(types)
        except Exception as e:
            print(f"Error loading data types: {e}")
            data_types.set([])
            chart_data_types.set([])
    
    @reactive.effect
    @reactive.event(input.selected_date, input.refresh_data)
    def load_daily_data():
        """Load daily data when date changes or refresh is clicked."""
        if not input.selected_date():
            return
        
        selected_date = input.selected_date()
        try:
            summary = api.get_daily_summary(selected_date)
            daily_data.set(summary)
            save_message.set("")
        except Exception as e:
            print(f"Error loading daily data: {e}")
            daily_data.set({"scalars": {}, "arrays": {}, "tasks": {}})
    
    @output
    @render.ui
    def date_display():
        """Display the selected date."""
        if input.selected_date():
            return ui.h4(f"Data for {input.selected_date().strftime('%A, %B %d, %Y')}")
        return ui.h4("Select a date")

    @output
    @render.ui
    def tasks_ui():
        """Render task completion checkboxes in the controls panel."""
        current_data_types = data_types()
        current_daily_data = daily_data()
        selected_date = input.selected_date()

        if not current_data_types or not isinstance(current_data_types, list) or not selected_date or not current_daily_data:
            return ui.div()

        tasks = current_daily_data.get("tasks", {})
        converted_tasks = {name: {"completed": td.get("completed", False), "exists": td.get("exists", False)} for name, td in tasks.items()}
        boolean_types = [dt for dt in current_data_types if dt.get("data_kind") == "boolean"
                         and dt.get("name") not in AUTOMATIC_METRICS | RETIRED_FORM_METRICS]
        # routine counters (AUTOMATIC_METRICS) and retired ones are left out: the rest shows every day
        visible = boolean_types

        if not visible:
            return ui.div()

        elements = [ui.h5("Task Completion")]
        for dt in visible:
            name = dt.get("name")
            current_value = converted_tasks.get(name, {}).get("completed", False)
            elements.extend([
                ui.row(
                    ui.column(6, ui.strong(f"{name.replace('_', ' ').title()}:")),
                    ui.column(6, ui.input_checkbox(
                        re.sub(r'[^a-zA-Z0-9_]', '_', f"boolean_{name}"),
                        "",
                        value=current_value
                    ))
                ),
                ui.hr()
            ])
        return ui.div(*elements)

    @output
    @render.ui
    def data_entries_ui():
        """Render the data entry interface."""
        current_data_types = data_types()
        current_daily_data = daily_data()
        selected_date = input.selected_date()
        
        # Check if data_types is valid
        if not current_data_types or not isinstance(current_data_types, list):
            return ui.div(
                ui.h4("Cannot connect to API"),
                ui.p("Please make sure the API server is running on http://localhost:8008"),
                ui.p(f"Data types: {len(current_data_types) if current_data_types else 0}")
            )
        
        if not selected_date:
            return ui.div("Please select a date...")
        
        # Check if we have daily data
        if not current_daily_data:
            return ui.div("Loading data...")
        
        # Validate that data_types contains dictionaries
        try:
            if current_data_types and not isinstance(current_data_types[0], dict):
                return ui.div(
                    ui.h4("API returned invalid data format"),
                    ui.p(f"Expected list of dictionaries, got: {type(current_data_types[0])}")
                )
        except (IndexError, TypeError):
            return ui.div("No data types available")
        
        # Convert API response format to expected format
        converted_entries = {}
        
        # Process scalars
        scalars = current_daily_data.get("scalars", {})
        for name, scalar_data in scalars.items():
            converted_entries[name] = {"value": scalar_data.get("value")}
        
        # Process arrays  
        arrays = current_daily_data.get("arrays", {})
        for name, array_data in arrays.items():
            converted_entries[name] = {"values": array_data.get("values", [])}
        
        # Process tasks
        tasks = current_daily_data.get("tasks", {}) 
        for name, task_data in tasks.items():
            converted_entries[name] = {"completed": task_data.get("completed", False)}
        
        # Group data types by kind, separating automatic values (Ultrahuman, Google Health, KovaaK's, car)
        scalar_types = [dt for dt in current_data_types if dt.get("data_kind") == "scalar" and dt.get("name") not in AUTOMATIC_METRICS]
        auto_scalar_types = [dt for dt in current_data_types
                             if dt.get("data_kind") in ("scalar", "boolean") and dt.get("name") in AUTOMATIC_METRICS]
        array_types = [dt for dt in current_data_types if dt.get("data_kind") == "array"]

        ui_elements = []
        
        # Scalar entries
        if scalar_types:
            ui_elements.append(ui.h4("Scalar Values"))
            for dt in scalar_types:
                name = dt.get("name")
                unit = dt.get("unit", "")
                current_value = converted_entries.get(name, {}).get("value")
                
                ui_elements.extend([
                    ui.row(
                        ui.column(4, ui.strong(f"{name.replace('_', ' ').title()}:")),
                        ui.column(4, ui.input_numeric(
                            f"scalar_{name}",
                            "",
                            value=current_value,
                        )),
                        ui.column(4, ui.span(f"({unit})" if unit else "", class_="text-muted"))
                    ),
                    ui.hr()
                ])
        
        # Array entries  
        if array_types:
            ui_elements.append(ui.h4("Array Values (Multiple per day)"))
            for dt in array_types:
                name = dt.get("name")
                unit = dt.get("unit", "")
                current_values = converted_entries.get(name, {}).get("values", [])
                values_str = ",".join(
                    str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
                    for v in current_values
                ) if current_values else ""
                
                ui_elements.extend([
                    ui.row(
                        ui.column(4, ui.strong(f"{name.replace('_', ' ').title()}:")),
                        ui.column(4, ui.input_text(
                            f"array_{name}",
                            "",
                            value=values_str,
                        )),
                        ui.column(4, ui.span(f"({unit})" if unit else "", class_="text-muted"))
                    ),
                    ui.hr()
                ])
        
        # Automatic values box (Ultrahuman, Google Health, KovaaK's and car)
        if auto_scalar_types:
            auto_elements = [ui.h4("Automatic Values")]
            for dt in auto_scalar_types:
                name = dt.get("name")
                unit = dt.get("unit", "")
                current_value = converted_entries.get(name, {}).get("value")
                
                if dt.get("data_kind") == "boolean":
                    task = current_daily_data.get("tasks", {}).get(name, {})
                    display_val = ("yes" if task.get("completed") else "no") if task.get("exists") else "—"
                elif current_value is None:
                    display_val = "—"
                elif name in CLOCK_METRICS:
                    minutes = round(current_value * 60) % (24 * 60)
                    display_val = f"{minutes // 60:02d}:{minutes % 60:02d}"
                    unit = ""
                elif name in WHOLE_METRICS:
                    display_val = f"{current_value:.0f}"
                else:
                    display_val = f"{current_value:.2f}"
                auto_elements.extend([
                    ui.row(
                        ui.column(4, ui.strong(f"{name.replace('_', ' ').title()}:")),
                        ui.column(4, ui.span(display_val)),
                        ui.column(4, ui.span(f"({unit})" if unit else "", class_="text-muted"))
                    ),
                    ui.hr()
                ])
            ui_elements.append(
                ui.card(
                    ui.card_header("Automatic Values"),
                    *auto_elements[1:]  # skip the h4, card_header replaces it
                )
            )
        
        # Add fallback if no UI elements were created
        if not ui_elements:
            ui_elements = [
                ui.h4("No data available"),
                ui.p("No data entries found for this date. Use the form fields to add new data.")
            ]
        
        return ui.div(*ui_elements)
    
    @reactive.effect
    @reactive.event(input.save_all)
    def save_all_changes():
        """Save all changes to the API."""
        current_data_types = data_types()
        
        if not input.selected_date() or not current_data_types or not isinstance(current_data_types, list):
            save_message.set("Cannot save: API not available")
            return
        
        target_date = input.selected_date()
        success_count = 0
        error_count = 0
        
        for dt in current_data_types:
            # Skip if not a proper dictionary  
            if not isinstance(dt, dict):
                continue
                
            name = dt.get("name")
            data_type_id = dt.get("id")
            kind = dt.get("data_kind")

            if name in AUTOMATIC_METRICS or name in RETIRED_FORM_METRICS:
                continue
            
            if not name or not data_type_id or not kind:
                continue
            
            try:
                if kind == "scalar":
                    input_id = f"scalar_{name}"
                    if hasattr(input, input_id.replace('-', '_')):
                        value = getattr(input, input_id.replace('-', '_'))()
                        if value is not None:
                            if api.update_scalar_entry(data_type_id, target_date, value):
                                success_count += 1
                            else:
                                error_count += 1
                
                elif kind == "array":
                    input_id = f"array_{name}"
                    if hasattr(input, input_id.replace('-', '_')):
                        values_str = getattr(input, input_id.replace('-', '_'))()
                        if values_str and values_str.strip():
                            try:
                                values = [float(v.strip()) for v in values_str.split(",") if v.strip()]
                                if values:
                                    if api.update_array_entry(data_type_id, target_date, values):
                                        success_count += 1
                                    else:
                                        error_count += 1
                            except ValueError:
                                error_count += 1
                
                elif kind == "boolean":
                    input_id = re.sub(r'[^a-zA-Z0-9_]', '_', f"boolean_{name}")
                    if hasattr(input, input_id):
                        completed = getattr(input, input_id)()
                        if api.update_task_entry(data_type_id, target_date, completed):
                            success_count += 1
                        else:
                            error_count += 1
            
            except Exception as e:
                error_count += 1
                print(f"Error saving {name}: {e}")
        
        # Update status message
        if error_count == 0:
            save_message.set(f"Successfully saved {success_count} entries!")
        else:
            save_message.set(f"Saved {success_count}, failed {error_count}")
        
        # Refresh data after save
        try:
            selected_date = input.selected_date()
            if selected_date:
                summary = api.get_daily_summary(selected_date)
                daily_data.set(summary)
        except Exception as e:
            print(f"Error refreshing data after save: {e}")
    
    @reactive.effect
    @reactive.event(input.import_ultrahuman)
    def import_ultrahuman_sleep():
        """Import health data from Ultrahuman API for the selected date."""
        selected_date = input.selected_date()
        if not selected_date:
            ultrahuman_message.set("Please select a date first")
            return
            
        ultrahuman_message.set(f"Importing health data from Ultrahuman for {selected_date}...")
        
        try:
            imported_count = fetch_and_save_ultrahuman_sleep(selected_date)
            if imported_count > 0:
                ultrahuman_message.set(f"Successfully imported {imported_count} health metrics for {selected_date}!")
            else:
                ultrahuman_message.set(f"No health data found for {selected_date} or data was already up to date.")
                
            # Refresh current day data since it was updated
            summary = api.get_daily_summary(selected_date)
            daily_data.set(summary)
                
        except Exception as e:
            ultrahuman_message.set(f"Error importing from Ultrahuman: {str(e)}")
            print(f"Ultrahuman import error: {e}")
    
    @reactive.effect
    @reactive.event(input.delete_day)
    def delete_current_day():
        """Delete all entries for the currently selected date."""
        selected_date = input.selected_date()
        if not selected_date:
            delete_day_message.set("Please select a date first")
            return

        current_data_types = data_types()
        if not current_data_types:
            delete_day_message.set("Cannot delete: data types not loaded")
            return

        deleted, errors = api.delete_day_entries(current_data_types, selected_date)

        if errors == 0:
            delete_day_message.set(f"Deleted all entries for {selected_date} ({deleted} removed).")
        else:
            delete_day_message.set(f"Deleted {deleted} entries with {errors} errors for {selected_date}.")

        # Refresh display
        try:
            summary = api.get_daily_summary(selected_date)
            daily_data.set(summary)
        except Exception as e:
            print(f"Error refreshing after delete: {e}")

    @reactive.effect
    @reactive.event(input.bulk_import_ultrahuman)
    def bulk_import_ultrahuman_all():
        """Import health data from Ultrahuman API for all dates in the database."""
        bulk_import_message.set("Starting bulk import for all dates...")
        
        try:
            # Get all unique dates from the database
            all_dates = get_all_dates_from_database()
            if not all_dates:
                bulk_import_message.set("No dates found in database")
                return
                
            total_dates = len(all_dates)
            bulk_import_message.set(f"Found {total_dates} dates. Starting import...")
            
            total_imported = 0
            success_count = 0
            error_count = 0
            
            for i, target_date in enumerate(all_dates, 1):
                try:
                    # Update progress
                    bulk_import_message.set(f"Processing {i}/{total_dates}: {target_date}...")
                    
                    # Import data for this date
                    imported_count = fetch_and_save_ultrahuman_sleep(target_date)
                    total_imported += imported_count
                    success_count += 1
                    
                    # Small delay to avoid overwhelming the API
                    import time
                    time.sleep(0.1)
                    
                except Exception as e:
                    error_count += 1
                    print(f"Error importing data for {target_date}: {e}")
                    continue
            
            # Final status
            if error_count == 0:
                bulk_import_message.set(f"Bulk import complete! Successfully imported {total_imported} metrics across {success_count} dates.")
            else:
                bulk_import_message.set(f"Bulk import finished with issues. Imported {total_imported} metrics from {success_count} dates. {error_count} dates failed.")
                
            # Refresh current day data if it was updated
            selected_date = input.selected_date()
            if selected_date:
                summary = api.get_daily_summary(selected_date)
                daily_data.set(summary)
                
        except Exception as e:
            bulk_import_message.set(f"Bulk import failed: {str(e)}")
            print(f"Bulk import error: {e}")
    
    @output
    @render.ui
    def chart_metric_select():
        """Render the metric dropdown populated from available data types."""
        types = chart_data_types()
        if not types:
            return ui.input_select("chart_metric", "Metric:", choices={"_": "(loading...)"})
        choices = {
            dt["name"]: dt["name"].replace("_", " ").title()
            for dt in types
            if isinstance(dt, dict) and dt.get("name")
        }
        return ui.input_select("chart_metric", "Metric:", choices=choices)

    @output
    @render_widget
    @reactive.event(input.plot_chart)
    def metric_chart():
        """Render a time-series plot for the chosen metric and timeframe."""
        types = chart_data_types()
        if not types:
            return go.Figure().add_annotation(text="No data types available", showarrow=False)

        metric_name = input.chart_metric()
        days = int(input.chart_timeframe())

        dt_info = next((dt for dt in types if dt.get("name") == metric_name), None)
        if not dt_info:
            return go.Figure().add_annotation(text="Metric not found", showarrow=False)

        data_kind = dt_info.get("data_kind")
        data_type_id = dt_info.get("id")
        unit = dt_info.get("unit", "")

        end_date = current_day()
        start_date = date(2020, 1, 1) if days == 0 else end_date - timedelta(days=days - 1)

        plot_dates = []
        plot_values = []

        FILL_ZERO_SCALARS = set(settings.tracking.chart_zero_scalars)  # from .env
        FILL_ZERO_ARRAYS = {"caffeine", "pushups", "pullups"}

        if data_kind == "scalar":
            entries = api.get_scalar_entries_range(data_type_id, start_date, end_date)
            if metric_name in FILL_ZERO_SCALARS:
                entry_map = {str(e["date"]): (e.get("value") or 0) for e in entries}
                current = start_date
                while current <= end_date:
                    plot_dates.append(current.isoformat())
                    plot_values.append(entry_map.get(current.isoformat(), 0))
                    current += timedelta(days=1)
            else:
                for e in entries:
                    v = e.get("value")
                    if v is not None:
                        plot_dates.append(e["date"])
                        plot_values.append(v)
        elif data_kind == "array":
            entries = api.get_array_entries_range(data_type_id, start_date, end_date)
            if metric_name in FILL_ZERO_ARRAYS:
                entry_map = {e["date"]: sum(e.get("values", []) or [0]) for e in entries}
                current = start_date
                while current <= end_date:
                    plot_dates.append(current.isoformat())
                    plot_values.append(entry_map.get(current.isoformat(), 0))
                    current += timedelta(days=1)
            else:
                for e in entries:
                    vals = e.get("values", [])
                    if vals:
                        plot_dates.append(e["date"])
                        plot_values.append(sum(vals))
        elif data_kind == "boolean":
            entries = api.get_task_entries_range(data_type_id, start_date, end_date)
            for e in entries:
                plot_dates.append(e["date"])
                plot_values.append(1 if e.get("completed", False) else 0)

        rolling_window = int(input.rolling_avg_window() or 0)

        title = metric_name.replace("_", " ").title()
        if data_kind == "array":
            title += " (sum per day)"
        ylabel = f"{title} ({unit})" if unit else title

        fig = go.Figure()
        if not plot_dates:
            fig.add_annotation(text="No data found for selected metric and timeframe", showarrow=False)
        elif data_kind == "boolean":
            fig.add_trace(go.Bar(x=plot_dates, y=plot_values, marker_color="steelblue", name=metric_name))
        else:
            fig.add_trace(go.Scatter(
                x=plot_dates, y=plot_values,
                mode="lines+markers",
                name="raw",
                line=dict(color="rgba(70,130,180,0.4)", width=1),
                marker=dict(size=3),
                fill="tozeroy",
                fillcolor="rgba(70,130,180,0.08)",
            ))
            if rolling_window > 1:
                rolling = pd.Series(plot_values).rolling(window=rolling_window, min_periods=1).mean().tolist()
                fig.add_trace(go.Scatter(
                    x=plot_dates, y=rolling,
                    mode="lines",
                    name=f"{rolling_window}-day avg",
                    line=dict(color="steelblue", width=2),
                ))
        fig.update_layout(
            title=title,
            yaxis_title=ylabel,
            xaxis_title="Date",
            template="plotly_white",
            height=450,
            margin=dict(l=60, r=20, t=50, b=50),
        )
        return fig

    @output
    @render.ui
    def air_series_select():
        """Render the checkboxes for the available air quality timeseries."""
        series = api.get_timeseries()
        if not series:
            return ui.p("No timeseries available (is the API running?)")
        choices = {s["name"]: s.get("description") or s["name"] for s in series}
        return ui.TagList(
            # Shiny pulls a checkbox group's options 10 px up, onto its label
            ui.tags.style("#air_series .shiny-options-group { margin-top: 0; }"),
            ui.input_checkbox_group("air_series", "Signals:", choices=choices, selected=[]),  # none at the start
        )

    @output
    @render_widget
    @reactive.event(input.plot_caffeine, ignore_none=False)
    def caffeine_chart():
        return build_caffeine_chart(caffeine_data())

    @reactive.Calc
    def caffeine_data():
        start, end = input.caf_start(), input.caf_end()
        if not start or not end or start > end:
            return None
        return api.caffeine_curve(start, end, float(input.caf_half_life() or 4.5))

    @render.ui
    @reactive.event(input.plot_caffeine, ignore_none=False)
    def caffeine_note():
        data = caffeine_data()
        if not data or not data.get("doses"):
            return ui.HTML("")
        peak = data.get("peak") or 0
        volume = data.get("volume_l") or 1
        doses = data["doses"]
        total = sum(d["mg"] for d in doses)
        last = max(datetime.fromisoformat(d["at"]) for d in doses)
        bits = [f"{len(doses)} dose{'s' if len(doses) != 1 else ''}, {total:.0f} mg in total",
                f"peak {peak:.2f} mg/l ({peak * volume:.0f} mg in the body)",
                f"last dose {last:%a %H:%M}",
                *_caffeine_bedtime_bits(data),
                f"model: {data.get('volume_l')} l volume of distribution "
                f"at {data.get('weight_kg')} kg, half-life {data.get('half_life_h')} h"]
        return ui.p(" · ".join(bits), class_="text-muted small mb-0")

    @output
    @render_widget
    @reactive.event(input.plot_air)
    def air_chart():
        """Plot the selected timeseries, one subplot per unit."""
        return build_air_chart(list(input.air_series() or []), int(input.air_timeframe()), bool(input.air_doors()))

    kovaaks_message = reactive.value("")
    kovaaks_version = reactive.value(0)  # increased after each import, reloads the scenario list
    kovaaks_colors: Dict[str, str] = {}  # scenario -> color, kept while it stays selected

    viscose_message = reactive.value("")

    def import_stats_files(chosen: Optional[List[Dict[str, Any]]]) -> str:
        """Send the stats files of a chosen folder that are not imported yet to the API;
        returns what happened."""
        files = [f for f in chosen or [] if f["name"].endswith("Stats.csv")]
        known = api.get_kovaaks_files()
        if known is None:
            return "API not reachable, nothing imported"
        if not files:
            return "No KovaaK's stats files ('... Stats.csv') in this folder"
        new = [f for f in files if f["name"] not in known]
        imported, unparsed, failed = 0, 0, 0
        for i in range(0, len(new), KOVAAKS_BATCH):
            batch = new[i:i + KOVAAKS_BATCH]
            result = api.upload_kovaaks_runs([(f["name"], Path(f["datapath"]).read_bytes()) for f in batch])
            if result is None:
                failed += len(batch)
            else:
                imported += result["imported"]
                unparsed += len(result["unparsed"])
        message = f"{imported} new runs imported, {len(files) - len(new)} were already there"
        if unparsed:
            message += f", {unparsed} without a readable score"
        if failed:
            message += f", {failed} failed (see log)"
        kovaaks_version.set(kovaaks_version.get() + 1)
        return message

    @reactive.effect
    @reactive.event(input.kovaaks_files)
    def import_kovaaks_files():
        kovaaks_message.set(import_stats_files(input.kovaaks_files()))

    @reactive.effect
    @reactive.event(input.viscose_files)
    def import_viscose_files():
        viscose_message.set(import_stats_files(input.viscose_files()))

    kovaaks_goals_version = reactive.value(0)  # raised after a goal changes
    kovaaks_goal_note = reactive.value(None)  # (ok, text) of the last goal change

    @reactive.calc
    def kovaaks_goals():
        """All goals with their status; reloaded after an import, a goal change, or every 5 minutes."""
        reactive.invalidate_later(300)
        kovaaks_version()
        kovaaks_goals_version()
        return api.get_kovaaks_goals() or []

    def _pct(value: Optional[float]) -> str:
        return f"{value * 100:.1f} %" if value is not None else "–"

    def _num(value: Optional[float]) -> str:
        return f"{value:g}" if value is not None else "–"

    def focus_card(goal: Dict[str, Any]) -> Any:
        """One current goal: cue, start, latest day, target."""
        judged, latest = goal.get("judged"), goal.get("latest")
        rows = []
        for key, label, fmt in (("score", "Score", _num), ("accuracy", "Accuracy", _pct), ("kills", "Kills", _num)):
            target = goal.get(f"target_{key}")
            if target is None:
                continue
            met = goal["met"].get(key)
            value = judged[key] if judged else None
            cell_class = "fw-bold " + ("text-success" if met else "text-body" if met is None else "text-danger")
            source = goal["baseline_source"].get(key)
            rows.append(ui.tags.tr(
                ui.tags.td(label),
                ui.tags.td(fmt(goal["baseline"].get(key)),
                           ui.span(" (measured)" if source == "measured" and goal["baseline"].get(key) is not None
                                   else "", class_="text-muted small")),
                ui.tags.td(fmt(value), class_=cell_class),
                ui.tags.td(("at least " if key == "kills" else "") + fmt(target)),
            ))
        if judged:
            when = f"{date.fromisoformat(judged['day']):%a %d.%m.}: middle of the first 3 of {judged['runs']} runs"
        elif goal["day_number"] < 1:
            when = "not started yet"
        else:
            when = "no day with 3 runs since the start yet"
        extra = None
        if latest and (not judged or latest["day"] != judged["day"]):
            extra = ui.p(f"{date.fromisoformat(latest['day']):%a %d.%m.}: only {latest['runs']} "
                         f"run{'s' if latest['runs'] != 1 else ''}, not counted (3 needed)",
                         class_="text-muted small mb-1")
        status = ("Target reached on the last counted day" if goal.get("all_met")
                  else "Not there yet" if goal.get("all_met") is False else None)
        return ui.card(
            ui.card_header(
                ui.span(goal["scenario"], class_="fw-bold"),
                ui.span(f"  day {goal['day_number']} · since {date.fromisoformat(goal['started_on']):%d.%m.}"
                        if goal["day_number"] >= 1 else f"  starts {date.fromisoformat(goal['started_on']):%a %d.%m.}",
                        class_="text-muted small"),
            ),
            ui.p(f"\u201c{goal['cue']}\u201d", class_="fs-4 fst-italic mb-2") if goal.get("cue") else None,
            ui.tags.table(
                ui.tags.thead(ui.tags.tr(ui.tags.th(""), ui.tags.th("Start"), ui.tags.th("Latest day"),
                                         ui.tags.th("Target"))),
                ui.tags.tbody(*rows),
                class_="table table-sm mb-1",
            ),
            ui.p(when, class_="text-muted small mb-1"),
            extra,
            ui.p(status, class_="small mb-1 " + ("text-success" if goal.get("all_met") else "text-muted")) if status else None,
            ui.p(goal["note"], class_="small mb-1") if goal.get("note") else None,
            ui.div(
                ui.tags.button("End focus", type="button", class_="btn btn-sm btn-outline-secondary me-1",
                               onclick=click_js("kovaaks_goal_end", goal["id"])),
                ui.tags.button("Remove", type="button", class_="btn btn-sm btn-outline-danger",
                               onclick=f"if (confirm('Remove this goal? (Ending it keeps it in the history.)')) "
                                       + click_js("kovaaks_goal_remove", goal["id"])),
            ),
        )

    def practice_card(practice: Optional[Dict[str, Any]]) -> Any:
        """Minutes played this week against the budget, and the weeks before."""
        if not practice:
            return ui.card(ui.card_header("Practice per week"), ui.p("API not reachable."))
        budget = practice["budget_minutes"]
        weeks = practice["weeks"]
        rows = []
        for i, week in enumerate(reversed(weeks)):
            minutes = week["minutes"]
            share = min(minutes / budget * 100, 100) if budget else 0
            over = minutes > budget * 1.1
            start = date.fromisoformat(week["week_start"])
            rows.append(ui.div(
                ui.div(
                    ui.span("This week" if i == 0 else f"{start:%d.%m.}", class_="fw-bold" if i == 0 else ""),
                    ui.span(f"{minutes:.0f} of {budget} min · {week['sittings']} sitting"
                            f"{'s' if week['sittings'] != 1 else ''}, {week['runs']} runs",
                            class_="small " + ("text-warning-emphasis" if over else "text-muted")),
                    class_="d-flex justify-content-between",
                ),
                ui.div(ui.div(class_="progress-bar " + ("bg-warning" if over else "bg-primary"),
                              style=f"width: {share:.0f}%"),
                       class_="progress mb-2", style="height: 6px" if i else "height: 10px"),
            ))
        return ui.card(
            ui.card_header("Practice per week"),
            *rows,
            ui.p(f"From the first run's start to the last run's end of each sitting (a break over "
                 f"{practice['session_gap_minutes']} min starts a new one). The budget is a ceiling as much "
                 f"as a target.", class_="text-muted small mb-0"),
        )

    @output
    @render.ui
    def kovaaks_focus():
        goals = [g for g in kovaaks_goals() if g["active"]]
        practice = api.get_kovaaks_practice(6)
        cards = [focus_card(g) for g in goals] or [ui.card(
            ui.card_header("Current focus"),
            ui.p("No current coaching goal. Add one below (New coaching goal), or the coaching session on the "
                 "Windows PC can send it through the API (POST /api/v1/kovaaks/goals).", class_="text-muted small"))]
        widths = [4] * min(len(cards), 2) + [4]
        if len(cards) > 2:
            widths = [12 // (len(cards) + 1)] * (len(cards) + 1)
        return ui.div(
            ui.layout_columns(*cards[:3], practice_card(practice), col_widths=widths[:len(cards[:3]) + 1]),
            ui.output_ui("kovaaks_goal_status"),
        )

    def goal_note() -> Any:
        note = kovaaks_goal_note()
        if not note:
            return None
        ok, text = note
        return ui.p(text, class_="small mt-2 mb-0 " + ("text-success" if ok else "text-danger"))

    @output
    @render.ui
    def kovaaks_goal_status():
        return goal_note()

    @output
    @render.ui
    def kovaaks_goal_message():
        return goal_note()

    @output
    @render.ui
    def kovaaks_goal_scenario_select():
        kovaaks_version()
        names = [sc["name"] for sc in api.get_kovaaks_scenarios()]
        return ui.input_selectize("kovaaks_goal_scenario", "Challenge:", choices=names,
                                  selected=names[0] if names else None, width="100%")

    @reactive.effect
    @reactive.event(input.kovaaks_goal_save)
    def _save_goal():
        def number(value):
            return None if value is None or value == "" else float(value)

        def fraction(value):
            value = number(value)
            return value / 100 if value is not None else None

        def whole(value):
            value = number(value)
            return int(round(value)) if value is not None else None

        body = {
            "scenario": input.kovaaks_goal_scenario() or "",
            "cue": (input.kovaaks_goal_cue() or "").strip() or None,
            "started_on": input.kovaaks_goal_start().isoformat() if input.kovaaks_goal_start() else None,
            "target_score": number(input.kovaaks_goal_t_score()),
            "target_accuracy": fraction(input.kovaaks_goal_t_acc()),
            "target_kills": whole(input.kovaaks_goal_t_kills()),
            "baseline_score": number(input.kovaaks_goal_b_score()),
            "baseline_accuracy": fraction(input.kovaaks_goal_b_acc()),
            "baseline_kills": whole(input.kovaaks_goal_b_kills()),
        }
        if not any(body[k] is not None for k in ("target_score", "target_accuracy", "target_kills")):
            kovaaks_goal_note.set((False, "Give at least one target."))
            return
        ok, result = api.kovaaks_goal_request("POST", "", body)
        kovaaks_goal_note.set((ok, f"Goal saved: {result['scenario']}." if ok else f"Not saved: {result}"))
        if ok:
            for field in ("kovaaks_goal_t_score", "kovaaks_goal_t_acc", "kovaaks_goal_t_kills",
                          "kovaaks_goal_b_score", "kovaaks_goal_b_acc", "kovaaks_goal_b_kills"):
                ui.update_numeric(field, value=None)
            ui.update_text("kovaaks_goal_cue", value="")
            kovaaks_goals_version.set(kovaaks_goals_version() + 1)

    @reactive.effect
    @reactive.event(input.kovaaks_goal_end)
    def _end_goal():
        goal_id = int(input.kovaaks_goal_end()["value"])
        today = current_day()
        ok, result = api.kovaaks_goal_request("PATCH", f"/{goal_id}", {"ended_on": today.isoformat()})
        kovaaks_goal_note.set((ok, "Focus ended; it stays in the history and on the chart." if ok
                               else f"Not ended: {result}"))
        kovaaks_goals_version.set(kovaaks_goals_version() + 1)

    @reactive.effect
    @reactive.event(input.kovaaks_goal_remove)
    def _remove_goal():
        goal_id = int(input.kovaaks_goal_remove()["value"])
        ok, result = api.kovaaks_goal_request("DELETE", f"/{goal_id}")
        kovaaks_goal_note.set((ok, "Goal removed." if ok else f"Not removed: {result}"))
        kovaaks_goals_version.set(kovaaks_goals_version() + 1)

    @output
    @render.text
    def kovaaks_status():
        """Display the KovaaK's import result."""
        return kovaaks_message()

    def goal_scenarios(scenarios: List[Dict[str, Any]]) -> List[str]:
        """The challenges of the current goals, spelled as in the list of challenges."""
        names = {sc["name"].strip().lower(): sc["name"] for sc in scenarios}
        chosen: List[str] = []
        for goal in kovaaks_goals():
            name = names.get(goal["scenario"].strip().lower())
            if goal["active"] and name and name not in chosen:
                chosen.append(name)
        return chosen[:len(KOVAAKS_COLORS)]

    goal_scenarios_shown = {"names": None}  # the goal challenges the selection was last set to

    @reactive.effect
    def _select_goal_scenarios():
        """When the current goals change (one added or ended), select their challenges."""
        names = tuple(sorted(g["scenario"].strip().lower() for g in kovaaks_goals() if g["active"]))
        before, goal_scenarios_shown["names"] = goal_scenarios_shown["names"], names
        if before is not None and names != before and names:
            with reactive.isolate():
                ui.update_selectize("kovaaks_scenarios", selected=goal_scenarios(api.get_kovaaks_scenarios()))

    @output
    @render.ui
    def kovaaks_scenario_select():
        """Selection of the challenges to plot, most recently played first."""
        kovaaks_version()
        scenarios = api.get_kovaaks_scenarios()
        if not scenarios:
            return ui.p("No runs imported yet.")
        # Grouped by type, each group most recently played first
        groups: Dict[str, Dict[str, str]] = {}
        for s in scenarios:
            group = KOVAAKS_KINDS.get(s.get("kind"), "Other")
            groups.setdefault(group, {})[s["name"]] = f"{s['name']} ({s['runs']} tries)"
        order = list(KOVAAKS_KINDS.values()) + ["Other"]
        with reactive.isolate():  # a goal change updates the selection itself (_select_goal_scenarios)
            selected = goal_scenarios(scenarios) or [scenarios[0]["name"]]
        return ui.input_selectize(
            "kovaaks_scenarios", f"Challenges (up to {len(KOVAAKS_COLORS)}):",
            choices={group: groups[group] for group in order if group in groups},
            selected=selected, multiple=True,
            options={"maxItems": len(KOVAAKS_COLORS)},
        )

    @output
    @render_widget
    def kovaaks_chart():
        """Plot the chosen challenges, or all challenges of a type."""
        kovaaks_version()
        show = input.kovaaks_show()
        if show != "chosen":
            # Most played first, they get the colors; the rest is gray
            scenarios = [s for s in api.get_kovaaks_scenarios() if s.get("kind") == show]
            scenarios.sort(key=lambda s: s["runs"], reverse=True)
            names = [s["name"] for s in scenarios]
            colors = {
                name: KOVAAKS_COLORS[i] if i < len(KOVAAKS_COLORS) else KOVAAKS_OTHER_COLOR
                for i, name in enumerate(names)
            }
            return build_kovaaks_chart(names, colors, goals=kovaaks_goals())

        selected = list(input.kovaaks_scenarios() or [])[:len(KOVAAKS_COLORS)]
        # A challenge keeps its color while selected, others don't repaint when one is removed
        for name in list(kovaaks_colors):
            if name not in selected:
                del kovaaks_colors[name]
        for name in selected:
            if name not in kovaaks_colors:
                kovaaks_colors[name] = next(c for c in KOVAAKS_COLORS if c not in kovaaks_colors.values())
        return build_kovaaks_chart(selected, kovaaks_colors, goals=kovaaks_goals())

    # Laundry tab

    @reactive.calc
    def laundry_runs():
        """Runs of the chosen timeframe; reloaded every minute."""
        reactive.invalidate_later(60)
        return api.get_laundry_runs(int(input.laundry_timeframe()))

    @output
    @render.ui
    def laundry_devices():
        """Current state of each machine."""
        reactive.invalidate_later(60)
        data = api.get_laundry_devices()
        if data is None:
            return ui.p("API not reachable", class_="text-danger")
        if not data.get("watching"):
            return ui.p("Not connected to Miele (no login, or the API just started)", class_="text-muted")
        blocks = []
        for device in sorted(data["devices"], key=lambda d: list(LAUNDRY_COLORS).index(d["device"])
                             if d["device"] in LAUNDRY_COLORS else 99):
            details = laundry_device_details(device)
            color = LAUNDRY_COLORS.get(device["device"], KOVAAKS_OTHER_COLOR)
            blocks.append(ui.div(
                ui.tags.strong(LAUNDRY_NAMES.get(device["device"], device["device"]),
                               style=f"border-left: 4px solid {color}; padding-left: 6px;"),
                ui.span(f" {device.get('model') or ''}", class_="text-muted small"),
                ui.div(device.get("status") or "unknown"),
                ui.div(" · ".join(details), class_="small") if details else None,
                class_="mb-3",
            ))
        return ui.div(*blocks)

    @output
    @render_widget
    def laundry_chart():
        runs = laundry_runs()
        if runs is None:
            return go.Figure().add_annotation(text="API not reachable", showarrow=False)
        return build_laundry_chart(runs, int(input.laundry_timeframe()))

    @output
    @render.data_frame
    def laundry_runs_table():
        return render.DataGrid(laundry_table(laundry_runs() or []), width="100%")

    # 3D printer tab

    @reactive.calc
    def printer_jobs():
        """Jobs of the chosen timeframe; reloaded every minute."""
        reactive.invalidate_later(60)
        return api.get_print_jobs(int(input.printer_timeframe()))

    @output
    @render.ui
    def printer_status():
        """Current state of the printer and its spools."""
        reactive.invalidate_later(30)
        data = api.get_printer_status()
        if data is None:
            return ui.p("API not reachable", class_="text-danger")
        if not data.get("configured"):
            return ui.p("No printer set up (python -m ippolit.collectors.bambu setup)", class_="text-muted")
        if data.get("switched_off"):
            headline, details = "Switched off", []
        elif not data.get("connected"):
            headline, details = "Not reachable (or the API just started)", []
        else:
            headline = {"IDLE": "Idle", "PREPARE": "Preparing", "RUNNING": "Printing", "PAUSE": "Paused",
                        "FINISH": "Finished", "FAILED": "Failed or cancelled"}.get(data.get("state"), data.get("state") or "unknown")
            details = [x for x in [
                data.get("job"),
                f"{data['percent']} %" if data.get("percent") is not None else None,
                f"layer {data['layer']} of {data['layers_total']}" if data.get("layer") and data.get("layers_total") else None,
                f"{_hours_minutes(data['remaining_minutes'])} left" if data.get("remaining_minutes") else None,
            ] if x]
        blocks = [ui.div(
            ui.tags.strong(data.get("model") or "3D printer"),
            ui.div(headline),
            ui.div(" · ".join(details), class_="small") if details else None,
            class_="mb-3",
        )]
        if data.get("connected"):
            temps = [f"{label} {value:.0f} °C" for label, value in (
                ("nozzle", data.get("nozzle_temp")), ("bed", data.get("bed_temp")), ("chamber", data.get("chamber_temp")),
            ) if value is not None]
            if temps:
                blocks.append(ui.div(" · ".join(temps), class_="small mb-3"))
            spools = []
            for spool in data.get("spools") or []:
                left = f"{spool['remain']} %" if spool.get("remain") is not None else "?"
                spools.append(ui.div(
                    ui.span(style=f"display:inline-block; width:0.9em; height:0.9em; border:1px solid #888; "
                                  f"border-radius:50%; background:#{spool.get('color') or 'ffffff'}; "
                                  f"margin-right:6px; vertical-align:middle;"),
                    ui.span(f"{'Slot ' + str(spool['slot']) if spool.get('slot') else 'External'}: "
                            f"{spool.get('name') or spool.get('material') or ''}, {left} left"),
                    ui.span(" (printing)", class_="text-muted") if spool.get("printing") else None,
                    class_="small",
                ))
            if spools:
                blocks.append(ui.div(ui.tags.strong("Spools"), *spools, class_="mb-3"))
            if data.get("ams_humidity") is not None:
                blocks.append(ui.div(
                    f"AMS: {data['ams_humidity']:.0f} % humidity"
                    + (f", {data['ams_temp']:.0f} °C" if data.get("ams_temp") is not None else ""),
                    class_="small text-muted"))
        return ui.div(*blocks)

    @output
    @render_widget
    def printer_chart():
        jobs = printer_jobs()
        if jobs is None:
            return go.Figure().add_annotation(text="API not reachable", showarrow=False)
        return build_printer_chart(jobs, int(input.printer_timeframe()))

    @output
    @render.data_frame
    def printer_jobs_table():
        return render.DataGrid(printer_table(printer_jobs() or []), width="100%")

    # Doors tab

    @output
    @render.ui
    def doors_status():
        """Each sensor's state, battery and signal, and the link to Zigbee2MQTT."""
        reactive.invalidate_later(60)  # for "last heard ... ago"; a change redraws it at once
        doors_newest()
        data = api.get_door_status()
        if data is None:
            return ui.p("API not reachable", class_="text-danger")
        if not data.get("configured"):
            return ui.p("Door sensors are switched off (IPPOLIT_ZIGBEE_ENABLED)", class_="text-muted")
        blocks = []
        if not data.get("connected"):
            blocks.append(ui.p("Not connected to the MQTT broker (is mosquitto.service running?)", class_="text-danger"))
        elif data.get("bridge") != "online":
            blocks.append(ui.p(f"Zigbee2MQTT is {data.get('bridge') or 'not reporting'} "
                               "(is zigbee2mqtt.service running and the dongle plugged in?)", class_="text-danger"))
        if data.get("permit_join"):
            until = _local(data["permit_join_end"]) if data.get("permit_join_end") else None
            blocks.append(ui.p("New devices may join" + (f" until {until:%H:%M}" if until else ""), class_="text-success small"))
        now = datetime.now()
        for sensor in data.get("sensors") or []:
            since = _local(sensor.get("since"))
            seen = _local(sensor.get("last_seen_at"))
            if sensor.get("is_open") is None:
                state, color = "unknown", "text-muted"
            else:
                state, color = ("Open", "text-danger") if sensor["is_open"] else ("Closed", "text-success")
            details = [x for x in [
                f"{sensor['battery']} % battery" if sensor.get("battery") is not None else None,
                f"signal {sensor['linkquality']}/255" if sensor.get("linkquality") is not None else None,
                f"last heard {_span_text((now - seen).total_seconds())} ago" if seen else None,
            ] if x]
            warnings = [x for x in [
                "cover open (tamper)" if sensor.get("tamper") else None,
                "battery low" if sensor.get("battery") is not None and sensor["battery"] <= 20 else None,
                "no report for over a day" if seen and now - seen > timedelta(hours=26) else None,
            ] if x]
            blocks.append(ui.div(
                ui.tags.strong(sensor["name"]),
                ui.div(ui.span(state, class_=f"{color} fw-bold"),
                       ui.span(f" since {since:%a %d.%m. %H:%M} ({_span_text((now - since).total_seconds())})" if since else "")),
                ui.div(" · ".join(details), class_="small text-muted") if details else None,
                ui.div(", ".join(warnings), class_="small text-warning") if warnings else None,
                class_="mb-3",
            ))
        if not data.get("sensors"):
            blocks.append(ui.p("No door sensor yet: pair one at http://localhost:8081 (Permit join).", class_="text-muted"))
        return ui.div(*blocks)

    doors_version = reactive.value(0)  # increased after a mark or a state set by hand
    doors_message = reactive.value("")

    def _doors_fingerprint():
        """The newest door change: the tab is only redrawn when it is a new one."""
        newest = api.get_door_events(None, datetime.now(timezone.utc) + timedelta(minutes=1), limit=1)
        return None if newest is None else [(e["id"], e["at"]) for e in newest]

    @reactive.poll(_doors_fingerprint, 10)
    def doors_newest():
        return _doors_fingerprint()

    @reactive.calc
    def doors_events():
        """Changes of the chosen timeframe; reloaded when there is a new one, or after a mark."""
        doors_newest()
        doors_version()
        end = datetime.now(timezone.utc)
        return api.get_door_events(end - timedelta(days=int(input.doors_timeframe())), end)

    @reactive.calc
    def presence_signals():
        doors_events()
        end = datetime.now(timezone.utc)
        return api.get_presence(end - timedelta(days=int(input.doors_timeframe())), end)

    @output
    @render.ui
    def presence_cards():
        """Per presence signal: its state, buttons to set it, and the openings to mark."""
        signals = presence_signals()
        if signals is None:
            return ui.p("API not reachable", class_="text-danger")
        events = doors_events() or []
        now = datetime.now()
        cards = []
        for signal in signals:
            since = _local(signal.get("since"))
            if signal.get("indoors") is None:
                state = ui.span("unknown", class_="text-muted fw-bold")
            else:
                state = ui.span("indoors" if signal["indoors"] else "away",
                                class_=("text-success" if signal["indoors"] else "text-danger") + " fw-bold")
            how = {"set": "set by hand", "door": f"{signal['door'].lower()} opened"}.get(signal.get("cause"), "")
            cards.append(ui.card(
                ui.card_header(f"{signal['name']} (from the {signal['door'].lower()})"),
                ui.div(
                    state,
                    ui.span(f" since {since:%a %d.%m. %H:%M}, {how}" if since else ""),
                    ui.span(" ", class_="ms-3"),
                    ui.tags.button("Indoors now", class_="btn btn-sm btn-outline-success ms-2",
                                   onclick=click_js("presence_set", {"id": signal["id"], "indoors": True})),
                    ui.tags.button("Away now", class_="btn btn-sm btn-outline-danger ms-2",
                                   onclick=click_js("presence_set", {"id": signal["id"], "indoors": False})),
                    class_="mb-2",
                ),
                ui.p("Every opening of the " + signal["door"].lower() + " flips it (leaving, coming back). Tick "
                     "\u201cNot leaving\u201d for an opening where nobody left or came in, and it is skipped. "
                     "\u201cIndoors now\u201d / \u201cAway now\u201d put it right if it is wrong; openings "
                     "after that flip it again.", class_="text-muted small"),
                ui.p(doors_message(), class_="small text-danger") if doors_message() else None,
                presence_openings(signal, events),
            ))
        return ui.div(*cards)

    @reactive.effect
    @reactive.event(input.door_not_leaving)
    def _mark_door_event():
        data = input.door_not_leaving()["value"]
        ok, result = api.door_request("PUT", f"events/{int(data['id'])}", {"not_leaving": bool(data["not_leaving"])})
        doors_message.set("" if ok else f"Not saved: {result}")
        doors_version.set(doors_version() + 1)

    @reactive.effect
    @reactive.event(input.presence_set)
    def _set_presence():
        data = input.presence_set()["value"]
        ok, result = api.door_request("POST", f"presence/{int(data['id'])}/set", {"indoors": bool(data["indoors"])})
        doors_message.set("" if ok else f"Not saved: {result}")
        doors_version.set(doors_version() + 1)

    @output
    @render_widget
    def doors_chart():
        doors_events()  # redrawn with the table
        return build_doors_chart(int(input.doors_timeframe()))

    @output
    @render.data_frame
    def doors_table_out():
        return render.DataGrid(doors_table(doors_events() or []), width="100%")

    # Vacuum tab

    @reactive.calc
    def vacuum_runs():
        """Runs of the chosen timeframe; reloaded every minute."""
        reactive.invalidate_later(60)
        return api.get_vacuum_runs(int(input.vacuum_timeframe()))

    @output
    @render.ui
    def vacuum_status():
        """Current state of the robot, its lifetime totals and its wearing parts."""
        reactive.invalidate_later(60)
        data = api.get_vacuum_status()
        if data is None:
            return ui.p("API not reachable", class_="text-danger")
        if not data.get("configured"):
            return ui.p("No login set up (python -m ippolit.collectors.mova setup)", class_="text-muted")
        if data.get("received_at") is None:
            return ui.p(f"No answer yet ({data.get('problem') or 'the API just started'})", class_="text-muted")
        details = [x for x in [
            f"battery {data['battery']} %" if data.get("battery") is not None else None,
            f"{data['run_minutes']} min, {data['run_area_m2']} m² so far"
            if data.get("cleaning") and data.get("run_minutes") is not None else None,
            f"error {data['error']}" if data.get("error") else None,
        ] if x]
        blocks = [ui.div(
            ui.tags.strong(data.get("name") or "Robot vacuum",
                           style=f"border-left: 4px solid {VACUUM_COLOR}; padding-left: 6px;"),
            ui.span(f" {data.get('model') or ''}", class_="text-muted small"),
            ui.div((data.get("state") or "unknown").capitalize()),
            ui.div(" · ".join(details), class_="small") if details else None,
            ui.div(f"Last answer {_local(data['received_at']).strftime('%H:%M')}: {data.get('problem')}",
                   class_="small text-danger") if not data.get("connected") else None,
            class_="mb-3",
        )]
        if data.get("total_runs") is not None:
            blocks.append(ui.div(
                ui.tags.strong("Since new"),
                ui.div(f"{data['total_runs']} cleanings, {data.get('total_hours')} h, {data.get('total_area_m2')} m²"),
                class_="small mb-3"))
        parts = [f"{label} {data[key]} %" for label, key in (
            ("main brush", "main_brush_left"), ("side brush", "side_brush_left"), ("filter", "filter_left"),
        ) if data.get(key) is not None]
        if parts:
            blocks.append(ui.div(ui.tags.strong("Life left"), ui.div(" · ".join(parts)), class_="small"))
        return ui.div(*blocks)

    @output
    @render_widget
    def vacuum_chart():
        runs = vacuum_runs()
        if runs is None:
            return go.Figure().add_annotation(text="API not reachable", showarrow=False)
        return build_vacuum_chart(runs, int(input.vacuum_timeframe()))

    @output
    @render.data_frame
    def vacuum_runs_table():
        return render.DataGrid(vacuum_table(vacuum_runs() or []), width="100%")

    # Notes tab

    notes_version = reactive.value(0)  # raised after a merge or an undo: reloads the list
    notes_selection = reactive.value(frozenset())  # ids ticked for merging
    notes_message = reactive.value(None)  # (ok, text) of the last merge or undo
    notes_unmerging = reactive.value(None)  # the merged note whose undo is being confirmed

    def notes_changed() -> None:
        notes_version.set(notes_version() + 1)

    notes_audio_message = reactive.value(None)  # (ok, text) of the last upload or retry
    inbox_seen = {"pending": None}  # file names pending at the last look

    def _inbox_key():
        inbox = api.get_note_inbox()
        return json.dumps(inbox, sort_keys=True) if inbox is not None else None

    @reactive.poll(_inbox_key, 5)
    def note_inbox():
        """Uploaded recordings waiting for dictate, and failed ones; changes only when they do, so
        nothing is redrawn while nothing happens."""
        key = _inbox_key()
        return json.loads(key) if key else None

    @reactive.effect
    def _inbox_finished():
        inbox = note_inbox()
        pending = {f["file"] for f in inbox["pending"]} if inbox else None
        before = inbox_seen["pending"]
        inbox_seen["pending"] = pending
        if before and pending is not None and before - pending:
            with reactive.isolate():
                notes_changed()  # dictate is done with one: its note is in the list now
                if not pending and (notes_audio_message() or (False,))[0]:
                    notes_audio_message.set((True, "Done: the note is in the list."))

    @reactive.effect
    @reactive.event(input.notes_audio)
    def _upload_note_audio():
        name = (input.notes_audio_name() or "").strip() or None
        texts, all_ok = [], True
        for f in input.notes_audio() or []:
            m = re.fullmatch(r"recording_(\d{4}-\d\d-\d\d_\d{6})\.\w+", f["name"])
            recorded = datetime.strptime(m.group(1), "%Y-%m-%d_%H%M%S").isoformat() if m else None
            ok, result = api.upload_note_audio(f["datapath"], f["name"], f.get("type"), name, recorded)
            all_ok &= ok
            texts.append(f"Sent ({round(f['size'] / 1024)} KB); the note follows." if ok else f"Not sent: {result}")
        notes_audio_message.set((all_ok, " ".join(texts)))
        if all_ok:
            ui.update_text("notes_audio_name", value="")

    @reactive.effect
    @reactive.event(input.notes_audio_retry)
    def _retry_note_audio():
        file = input.notes_audio_retry()["value"]
        ok, result = api.note_request("POST", f"/inbox/failed/{file}/retry")
        notes_audio_message.set((ok, "Trying again." if ok else f"Not retried: {result}"))

    @reactive.effect
    @reactive.event(input.notes_audio_discard)
    def _discard_note_audio():
        file = input.notes_audio_discard()["value"]
        ok, result = api.note_request("POST", f"/inbox/failed/{file}/discard")
        notes_audio_message.set((ok, "Put aside (kept in voice_inbox/failed/discarded on the PC)." if ok
                                 else f"Not put aside: {result}"))

    @render.ui
    def notes_inbox_status():
        message, inbox = notes_audio_message(), note_inbox()
        parts = []
        if message:
            ok, text = message
            parts.append(ui.p(text, class_="small mb-1 " + ("text-success" if ok else "text-danger")))
        if inbox and inbox["pending"]:
            n = len(inbox["pending"])
            since = min(datetime.fromisoformat(f["uploaded_at"]) for f in inbox["pending"])
            parts.append(ui.p(f"Turning {n} recording{'s' if n != 1 else ''} into a note "
                              f"(waiting since {since:%H:%M}) ...", class_="small mb-1 text-primary"))
        for f in (inbox or {}).get("failed", []):
            when = datetime.fromisoformat(f.get("recorded_at") or f["uploaded_at"])
            reason = (f.get("error") or "unknown reason").splitlines()[0][:160]
            parts.append(ui.div(
                ui.span(f"Recording of {when:%d.%m. %H:%M} failed: {reason} ", class_="small text-danger"),
                ui.tags.button("Try again", type="button", class_="btn btn-sm btn-outline-secondary py-0 me-1",
                               onclick=click_js("notes_audio_retry", f["file"])),
                ui.tags.button("Discard", type="button", class_="btn btn-sm btn-outline-secondary py-0",
                               onclick=click_js("notes_audio_discard", f["file"])),
                class_="mb-1",
            ))
        return ui.div(*parts) if parts else None

    @reactive.calc
    def dictated_notes():
        """Notes of the chosen timeframe that contain the search text; reloaded every minute."""
        reactive.invalidate_later(60)
        notes_version()
        return api.get_notes(int(input.notes_timeframe()), (input.notes_search() or "").strip())

    @reactive.effect
    @reactive.event(input.note_pick)
    def pick_note():
        note_id = int(input.note_pick()["value"])
        notes_selection.set(notes_selection() ^ {note_id})

    @output
    @render.ui
    def notes_picked():
        n = len(notes_selection())
        return ui.p(f"{n} note{'s' if n != 1 else ''} ticked" if n else "Tick notes to merge them.",
                    class_="small mb-1")

    @ui.bind_task_button(button_id="notes_merge")
    @reactive.extended_task
    async def merge_task(ids: List[int], title: Optional[str]):
        # in a thread: the model may take minutes, and the website stays usable meanwhile
        return await asyncio.to_thread(api.note_request, "POST", "/merge", {"ids": ids, "title": title}, 2000)

    @reactive.effect
    @reactive.event(input.notes_merge)
    def start_merge():
        shown = {int(n["id"]) for n in dictated_notes() or []}
        ids = sorted(notes_selection() & shown)
        if len(ids) < 2:
            notes_message.set((False, "Tick at least two notes of the list."))
            return
        notes_message.set((True, f"Merging {len(ids)} notes; the local model writes the summary "
                                 "(a minute or two, longer if it has to be loaded) ..."))
        merge_task.invoke(ids, (input.notes_merge_title() or "").strip() or None)

    @reactive.effect
    def merge_done():
        if merge_task.status() != "success":
            return
        ok, result = merge_task.result()
        with reactive.isolate():
            if ok:
                notes_message.set((True, f"Merged into \u201c{result.get('title')}\u201d. Undo merge on it brings "
                                         "the notes back."))
                notes_selection.set(frozenset())
                ui.update_text("notes_merge_title", value="")
                notes_changed()
            else:
                notes_message.set((False, f"Not merged: {result}"))

    @output
    @render.ui
    def notes_merge_status():
        message = notes_message()
        if not message:
            return None
        ok, text = message
        return ui.p(text, class_="small mt-2 " + ("text-success" if ok else "text-danger"))

    @reactive.effect
    @reactive.event(input.note_unmerge)
    def ask_unmerge():
        note_id = int(input.note_unmerge()["value"])
        note = next((n for n in dictated_notes() or [] if int(n["id"]) == note_id), None)
        if note is None:
            return
        notes_unmerging.set(note)
        count = len(note.get("merged_from") or [])
        ui.modal_show(ui.modal(
            ui.p("Undo the merge ", ui.tags.strong(note.get("title") or "merged note"),
                 f"? Its {count} notes come back as they were, and the merged note with its summary is removed."),
            title="Undo merge",
            footer=ui.div(
                ui.modal_button("Cancel"),
                ui.input_action_button("note_unmerge_confirm", "Undo merge", class_="btn-primary"),
                class_="d-flex gap-2",
            ),
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.note_unmerge_confirm)
    def unmerge():
        note = notes_unmerging()
        ui.modal_remove()
        notes_unmerging.set(None)
        if note is None:
            return
        ok, result = api.note_request("POST", f"/{note['id']}/unmerge")
        if ok:
            notes_message.set((True, f"Merge undone: {len(result['restored'])} notes are back."))
        else:
            notes_message.set((False, f"Not undone: {result}"))
        notes_changed()

    @output
    @render.ui
    def notes_count():
        notes = dictated_notes()
        if notes is None:
            return ui.p("API not reachable", class_="text-danger")
        return ui.p(f"{len(notes)} note{'s' if len(notes) != 1 else ''}", class_="small")

    @output
    @render.ui
    def notes_list():
        notes = dictated_notes()
        if notes is None:
            return ui.p("API not reachable", class_="text-danger")
        if not notes:
            return ui.p("No notes here. Record one with: dictate record", class_="text-muted")
        # The ticks are read without depending on them: ticking does not redraw the list, and a
        # redraw (every minute) keeps them
        with reactive.isolate():
            picked = notes_selection()
        return ui.div(*[note_card(note, int(note["id"]) in picked) for note in notes])

    # Sleep tab

    @reactive.calc
    def sleep_series() -> Dict[str, Dict[date, float]]:
        """Every sleep variable over the chosen timeframe, as {name: {night: value}}."""
        input.refresh_data()      # reactive dependency: reload when refresh is clicked
        nights = int(input.sleep_timeframe())
        end = date.today()
        start = end - timedelta(days=nights - 1)
        ids = {dt.get("name"): dt.get("id") for dt in chart_data_types()}
        series: Dict[str, Dict[date, float]] = {}
        for name in SLEEP_METRICS:
            if name not in ids:
                continue
            values = {}
            for entry in api.get_scalar_entries_range(ids[name], start, end):
                if entry.get("value") is not None:
                    values[date.fromisoformat(entry["date"])] = entry["value"]
            if values:
                series[name] = values
        return series

    @output
    @render.ui
    def sleep_last_night():
        """The newest night, with the phases underneath."""
        series = sleep_series()
        nights = sleep_nights(series)
        if not nights:
            return ui.p("No sleep recorded yet.", class_="text-muted")
        night = nights[-1]
        total = series.get(SLEEP_TOTAL, {}).get(night)
        actual = series.get(SLEEP_ACTUAL, {}).get(night)
        lines = [
            ui.div(ui.tags.strong(night.strftime("%A %d.%m.%Y"))),
            ui.div(f"{sleep_clock(series.get('sleep_start', {}).get(night))} – "
                   f"{sleep_clock(series.get('sleep_end', {}).get(night))}", class_="small"),
            ui.div(f"{total:.2f} h in bed" if total is not None else "hours not recorded"),
            ui.div(f"{actual:.2f} h asleep" if actual is not None else "", class_="small text-muted"),
        ]
        for name, (label, color) in SLEEP_PHASES.items():
            value = series.get(name, {}).get(night)
            if value is not None:
                lines.append(ui.div(
                    ui.tags.span(label, style=f"border-left: 4px solid {color}; padding-left: 6px;"),
                    ui.tags.span(f" {value:.2f} h", class_="text-muted"), class_="small"))
        if night < date.today() - timedelta(days=1):
            lines.append(ui.div(f"nothing newer than {night.isoformat()}",
                                class_="small text-warning mt-2"))
        return ui.div(*lines)

    @output
    @render_widget
    def sleep_chart():
        return build_sleep_chart(sleep_series())

    @output
    @render.data_frame
    def sleep_nights_table():
        return render.DataGrid(sleep_table(sleep_series()), width="100%")

    # Tasks tab

    task_version = reactive.value(0)  # raised after every change: reloads tasks and tags
    task_form_version = reactive.value(0)  # raised to empty the new-task form
    task_add_message = reactive.value("")
    # set by add_task: the next tag-choices update must not put the added task's tags back into the
    # emptied form (input.task_tags still holds them until the browser reports the new, empty form)
    task_form_cleared = {"pending": False}
    task_tag_message = reactive.value("")
    task_edit_message = reactive.value("")
    task_editing = reactive.value(None)  # the task (dict) in the edit dialog

    def tasks_changed() -> None:
        task_version.set(task_version() + 1)

    @reactive.calc
    def task_tags():
        task_version()
        return api.get_task_tags()

    def tag_names() -> List[str]:
        return [t["name"] for t in task_tags() or []]

    def tag_colors() -> Dict[str, str]:
        return {t["name"]: t["color"] for t in task_tags() or []}

    @reactive.effect
    def update_task_tag_choices():
        """Tag choices of the filter, the new-task form and the delete box, keeping what is chosen."""
        tags = task_tags()
        if tags is None:
            return
        names = [t["name"] for t in tags]
        with reactive.isolate():
            chosen_filter = [n for n in input.task_filter_tags() if n in names]
            try:
                chosen_form = list(input.task_tags() or [])
            except Exception:
                chosen_form = []
        if task_form_cleared["pending"]:
            task_form_cleared["pending"] = False
            chosen_form = []
        ui.update_selectize("task_filter_tags", choices=names, selected=chosen_filter)
        ui.update_selectize("task_tags", choices=sorted(set(names) | set(chosen_form), key=str.casefold),
                            selected=chosen_form)
        ui.update_select("task_tag_delete_name", choices={"": "tag to delete", **{
            t["name"]: f"{t['name']} ({t['tasks']} task{'s' if t['tasks'] != 1 else ''})" for t in tags}})

    @reactive.effect
    @reactive.event(input.date_clear)
    def clear_date_input():
        session.send_input_message(input.date_clear()["value"], {"value": None})

    @output
    @render.ui
    def task_form():
        task_form_version()
        with reactive.isolate():
            names = tag_names()
        return ui.div(
            ui.input_text("task_title", None, placeholder="What needs doing?", width="100%"),
            ui.input_selectize(
                "task_tags", "Tags:", choices=names, multiple=True, width="100%",
                options={"create": True, "placeholder": "choose, or type a new tag",
                         "plugins": ["remove_button"]},
            ),
            ui.layout_columns(
                optional_date("task_planned", "Planned:"),
                optional_date("task_due", "Due:"),
                col_widths=[6, 6],
            ),
            ui.input_text_area("task_notes", None, placeholder="Notes (optional)", rows=2, width="100%"),
        )

    @reactive.effect
    @reactive.event(input.task_add)
    def add_task():
        title = (input.task_title() or "").strip()
        if not title:
            task_add_message.set("Enter a title first.")
            return
        ok, result = api.task_request("POST", "/", {
            "title": title,
            "notes": input.task_notes() or None,
            "tags": list(input.task_tags() or []),
            "planned_date": input.task_planned().isoformat() if input.task_planned() else None,
            "due_date": input.task_due().isoformat() if input.task_due() else None,
        })
        if not ok:
            task_add_message.set(f"Not saved: {result}")
            return
        task_add_message.set(f"Added: {result['title']}")
        task_form_cleared["pending"] = True
        task_form_version.set(task_form_version() + 1)
        tasks_changed()

    @output
    @render.text
    def task_add_status():
        return task_add_message()

    @reactive.calc
    def task_results():
        task_version()
        reactive.invalidate_later(900)  # "overdue" and "today" move on at midnight
        period = input.task_period()
        params: Dict[str, Any] = {
            "status": input.task_status(),
            "tag": list(input.task_filter_tags() or []),
            "tag_mode": input.task_tag_mode(),
            "untagged": "true" if input.task_untagged() else None,
            "q": (input.task_search() or "").strip() or None,
            "sort": input.task_sort(),
            "hide_done_routines": "true",  # a done routine task never shows
        }
        if period == "overdue":
            params["overdue"] = "true"
        elif period != "any":
            start, end = task_period_range(period, current_day(), input.task_range())
            params.update({
                "date_field": input.task_date_field(),
                "start": start.isoformat() if start else None,
                "end": end.isoformat() if end else None,
                "without_date": "true" if input.task_without_date() else None,
            })
        return api.get_tasks(**params)

    @output
    @render.text
    def task_list_title():
        result = task_results()
        if not result or "error" in result:
            return "Tasks"
        n = result["total"]
        kind = {"open": "open task", "done": "done task", "all": "task"}[input.task_status()]
        return f"{n} {kind}{'s' if n != 1 else ''}"

    @output
    @render.ui
    def task_list():
        result = task_results()
        if result is None:
            return ui.p("API not reachable", class_="text-danger")
        if "error" in result:
            return ui.p(f"Filter not possible: {result['error']}", class_="text-danger")
        tasks = result["tasks"]
        if not tasks:
            return ui.p("No tasks match the filter.", class_="text-muted")
        today = current_day()
        colors = tag_colors()
        if input.task_sort() != "auto":
            return ui.div(*[task_row(t, colors, today) for t in tasks])
        blocks, current = [], None
        for task in tasks:
            group = task_group(task, today)
            if group != current:
                current = group
                blocks.append(ui.h6(group, class_="mt-3 mb-1 text-uppercase small fw-bold",
                                    style=f"color: {TASK_OVERDUE_COLOR};" if group == "Overdue" else "color: #666;"))
            blocks.append(task_row(task, colors, today))
        return ui.div(*blocks)

    def find_task(task_id: int) -> Optional[Dict[str, Any]]:
        ok, task = api.task_request("GET", f"/{task_id}")
        return task if ok else None

    @reactive.effect
    @reactive.event(input.task_toggle)
    def toggle_task():
        task = find_task(int(input.task_toggle()["value"]))
        if task is None:
            tasks_changed()
            return
        api.task_request("POST", f"/{task['id']}/{'reopen' if task['done'] else 'complete'}")
        tasks_changed()

    @reactive.effect
    @reactive.event(input.task_tag_click)
    def filter_by_clicked_tag():
        ui.update_selectize("task_filter_tags", selected=[input.task_tag_click()["value"]])
        ui.update_checkbox("task_untagged", value=False)

    @reactive.effect
    @reactive.event(input.task_filter_reset)
    def reset_task_filter():
        ui.update_radio_buttons("task_status", selected="open")
        ui.update_text("task_search", value="")
        ui.update_selectize("task_filter_tags", selected=[])
        ui.update_radio_buttons("task_tag_mode", selected="any")
        ui.update_checkbox("task_untagged", value=False)
        ui.update_select("task_period", selected="any")
        ui.update_checkbox("task_without_date", value=False)
        ui.update_select("task_sort", selected="auto")

    @reactive.effect
    @reactive.event(input.task_edit)
    def open_task_editor():
        task = find_task(int(input.task_edit()["value"]))
        if task is None:
            tasks_changed()
            return
        task_editing.set(task)
        task_edit_message.set("")
        names = sorted(set(tag_names()) | set(task["tags"]), key=str.casefold)
        ui.modal_show(ui.modal(
            ui.input_text("edit_title", "Title:", value=task["title"], width="100%"),
            ui.input_selectize(
                "edit_tags", "Tags:", choices=names, selected=task["tags"], multiple=True, width="100%",
                options={"create": True, "placeholder": "choose, or type a new tag", "plugins": ["remove_button"]},
            ),
            ui.layout_columns(
                optional_date("edit_planned", "Planned:", task.get("planned_date")),
                optional_date("edit_due", "Due:", task.get("due_date")),
                optional_date("edit_completed", "Completed:", task.get("completed_date")),
                col_widths=[4, 4, 4],
            ),
            ui.input_text_area("edit_notes", "Notes:", value=task.get("notes") or "", rows=4, width="100%"),
            ui.p("A task is done when it has a completion date.", class_="text-muted small"),
            ui.output_text("task_edit_status"),
            title="Edit task",
            footer=ui.div(
                ui.input_action_button("task_edit_delete", "Delete", class_="btn-outline-danger me-auto"),
                ui.modal_button("Cancel"),
                ui.input_action_button("task_edit_save", "Save", class_="btn-primary"),
                class_="d-flex w-100 gap-2",
            ),
            size="l",
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.task_edit_save)
    def save_task_edit():
        task = task_editing()
        if task is None:
            return
        day = lambda value: value.isoformat() if value else None  # noqa: E731
        ok, result = api.task_request("PATCH", f"/{task['id']}", {
            "title": (input.edit_title() or "").strip(),
            "tags": list(input.edit_tags() or []),
            "planned_date": day(input.edit_planned()),
            "due_date": day(input.edit_due()),
            "completed_date": day(input.edit_completed()),
            "notes": input.edit_notes() or None,
        })
        if not ok:
            task_edit_message.set(f"Not saved: {result}")
            return
        ui.modal_remove()
        task_editing.set(None)
        tasks_changed()

    @output
    @render.text
    def task_edit_status():
        return task_edit_message()

    @reactive.effect
    @reactive.event(input.task_edit_delete)
    def ask_delete_task():
        task = task_editing()
        if task is None:
            return
        ui.modal_show(ui.modal(
            ui.p("Delete the task ", ui.tags.strong(task["title"]), "? This cannot be undone."),
            title="Delete task",
            footer=ui.div(
                ui.modal_button("Cancel"),
                ui.input_action_button("task_delete_confirm", "Delete", class_="btn-danger"),
                class_="d-flex gap-2",
            ),
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.task_delete_confirm)
    def delete_task():
        task = task_editing()
        if task is not None:
            api.task_request("DELETE", f"/{task['id']}")
        ui.modal_remove()
        task_editing.set(None)
        tasks_changed()

    @output
    @render.ui
    def task_tag_overview():
        tags = task_tags()
        if tags is None:
            return ui.p("API not reachable", class_="text-danger")
        return ui.div(*[
            ui.tags.span(
                f"{t['name']} {t['open_tasks']}", class_="badge rounded-pill me-1 mb-1",
                style=f"background-color: {t['color']}; cursor: pointer;",
                title=f"{t['open_tasks']} open, {t['tasks']} in all; click to show only these",
                onclick=click_js("task_tag_click", t["name"]),
            )
            for t in tags
        ], class_="mb-2")

    @reactive.effect
    @reactive.event(input.task_tag_add)
    def add_task_tag():
        name = " ".join((input.task_new_tag() or "").split())
        if not name:
            task_tag_message.set("Type a tag name first.")
            return
        ok, result = api.task_request("POST", "/tags", {"name": name})
        task_tag_message.set(f"Tag '{result['name']}' added." if ok else str(result))
        if ok:
            ui.update_text("task_new_tag", value="")
            tasks_changed()

    @reactive.effect
    @reactive.event(input.task_tag_delete)
    def ask_delete_task_tag():
        name = input.task_tag_delete_name()
        if not name:
            task_tag_message.set("Choose the tag to delete.")
            return
        used = next((t["tasks"] for t in task_tags() or [] if t["name"] == name), 0)
        ui.modal_show(ui.modal(
            ui.p("Delete the tag ", ui.tags.strong(name), "?"),
            ui.p(f"It is removed from {used} task{'s' if used != 1 else ''}; the tasks stay." if used
                 else "No task has it."),
            title="Delete tag",
            footer=ui.div(
                ui.modal_button("Cancel"),
                ui.input_action_button("task_tag_delete_confirm", "Delete", class_="btn-danger"),
                class_="d-flex gap-2",
            ),
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.task_tag_delete_confirm)
    def delete_task_tag():
        name = input.task_tag_delete_name()
        ui.modal_remove()
        if not name:
            return
        ok, result = api.task_request("DELETE", f"/tags/{requests.utils.quote(name, safe='')}")
        task_tag_message.set(f"Tag '{name}' deleted." if ok else str(result))
        tasks_changed()

    @output
    @render.text
    def task_tag_status():
        return task_tag_message()

    # Food tab

    @reactive.effect
    def set_todays_dates():
        """app_ui is built once when the app starts, so its date defaults are that day's: set today's
        date for every new session (runs once, it reads no reactive value). Today is the tracking day
        (before 04:00 still yesterday, ippolit.day); symptoms keep calendar days."""
        ui.update_date("selected_date", value=current_day())
        ui.update_date_range("task_range", start=current_day(), end=current_day() + timedelta(days=30))
        ui.update_date_range("food_range", start=current_day() - timedelta(days=30), end=current_day())
        ui.update_date("food_day", value=food_today())
        ui.update_date("sym_day", value=date.today())
        ui.update_date("caf_start", value=current_day() - timedelta(days=2))
        ui.update_date("caf_end", value=current_day())

    food_version = reactive.value(0)  # raised after every change: reloads foods and entries
    food_quick_message = reactive.value(None)  # (text, entry id for undo)
    food_log_message = reactive.value("")
    food_edit_message = reactive.value("")
    food_editing = reactive.value(None)  # the entry (dict) in the edit dialog
    food_item_editing = reactive.value(None)  # the food (dict, or {} for a new one) in the food dialog

    def food_changed() -> None:
        food_version.set(food_version() + 1)

    @reactive.calc
    def food_items_all():
        food_version()
        ok, result = api.food_request("GET", "/items", params={"include_inactive": "true"})
        return result["items"] if ok else None

    def food_items_active() -> List[Dict[str, Any]]:
        return [i for i in food_items_all() or [] if i["active"]]

    @reactive.effect
    def update_food_choices():
        items = food_items_all()
        if items is None:
            return
        with reactive.isolate():
            chosen = input.food_item()
            chosen_filter = input.food_filter_item()
        active = [i for i in items if i["active"]]
        choices = food_choices(active)
        ui.update_select("food_item", choices=choices, selected=chosen if chosen in choices else next(iter(choices)))
        filters = {"": "all foods", **{str(i["id"]): i["name"] for i in items}, FOOD_FREE: "free-text entries"}
        ui.update_select("food_filter_item", choices=filters, selected=chosen_filter if chosen_filter in filters else "")

    def food_plan_day() -> date:
        return input.food_day() or food_today()

    @reactive.calc
    def food_plan_state():
        """[(food, entry logged on the plan day or None)] for a weekday; None on weekends."""
        food_version()
        day = food_plan_day()
        if day.weekday() >= 5:
            return None
        ok, result = api.food_request("GET", "/plan", params={"day": day.isoformat()})  # WEEKDAY_PLAN in food_service
        return result["plan"] if ok else None

    @output
    @render.ui
    def food_plan():
        state = food_plan_state()
        if not state:
            return None
        day = food_plan_day()
        rows = []
        for p in state:
            item, entry, parts = p["item"], p["logged"], p["parts"]
            missing_parts = [(x["item"], x.get("amount") or 1) for x in parts if not x["logged"]]
            if p["status"] == "logged":
                when = (entry.get("time") or "") if entry else "as parts"
                rows.append(ui.div(
                    ui.span("✓", class_="text-success fw-bold", style="width: 1.2em;"),
                    ui.span(item["name"], class_="flex-grow-1 text-muted"),
                    ui.span(when, class_="small text-muted font-monospace"),
                    class_="d-flex align-items-center gap-2 py-1"))
                continue
            done_parts = [x["item"]["name"] for x in parts if x["logged"]]
            rows.append(ui.div(
                ui.span("◐" if p["status"] == "partly" else "○", class_="text-muted", style="width: 1.2em;"),
                ui.div(
                    ui.div(item["name"], style="font-weight: 500;"),
                    ui.div("logged: " + ", ".join(done_parts), class_="small text-muted") if done_parts else None,
                    ui.div(
                        ui.span("only:", class_="small text-muted me-1"),
                        *[ui.tags.button(part_label({"name": m["name"], "amount": a}), type="button",
                                         class_="btn btn-link btn-sm p-0 me-2 text-success",
                                         onclick=click_js("food_plan_log", {"item": int(m["id"]), "amount": a}))
                          for m, a in missing_parts],
                    ) if missing_parts and p["status"] == "open" else None,
                    class_="flex-grow-1",
                ),
                ui.tags.button("Log rest" if p["status"] == "partly" else "Log", type="button",
                               class_="btn btn-sm btn-success",
                               onclick=click_js("food_plan_rest", int(item["id"])) if p["status"] == "partly"
                               else click_js("food_plan_log", int(item["id"]))),
                class_="d-flex align-items-start gap-2 py-1"))
        missing = sum(1 for p in state if p["status"] != "logged")
        label = short_day(day, food_today())
        return ui.card(
            ui.card_header(f"Usual weekday · {label}"),
            ui.card_body(
                *rows,
                ui.input_action_button("food_plan_all", f"Log all {missing}", class_="btn-outline-success btn-sm mt-1")
                if missing > 1 else None,
                fillable=False, gap="0",
            ),
        )

    def log_planned(item_id: int, amount: float = 1.0) -> Optional[Dict[str, Any]]:
        day = food_plan_day()
        body: Dict[str, Any] = {"item_id": item_id, "amount": amount}
        if day != food_today():
            body["day"] = day.isoformat()  # another day: no time; today: the API takes now
        ok, result = api.food_request("POST", "/entries", body)
        return result if ok else None

    @reactive.effect
    @reactive.event(input.food_plan_log)
    def log_one_planned():
        value = input.food_plan_log()["value"]  # a meal/food id, or {item, amount} for a part
        if isinstance(value, dict):
            log_planned(int(value["item"]), value["amount"])
        else:
            log_planned(int(value))
        food_changed()

    def log_rest(p: Dict[str, Any]) -> None:
        """A partly logged meal: log its parts that are still missing, each on its own."""
        for x in p["parts"]:
            if not x["logged"]:
                log_planned(int(x["item"]["id"]), x.get("amount") or 1)

    @reactive.effect
    @reactive.event(input.food_plan_rest)
    def log_rest_planned():
        meal_id = int(input.food_plan_rest()["value"])
        p = next((p for p in food_plan_state() or [] if p["item"]["id"] == meal_id), None)
        if p is not None:
            log_rest(p)
        food_changed()

    @reactive.effect
    @reactive.event(input.food_plan_all)
    def log_all_planned():
        for p in food_plan_state() or []:
            if p["status"] == "open":
                log_planned(int(p["item"]["id"]))
            elif p["status"] == "partly":
                log_rest(p)
        food_changed()

    @output
    @render.ui
    def food_quick_buttons():
        items = food_items_all()
        if items is None:
            return ui.p("API not reachable", class_="text-danger")
        by_id = {i["id"]: i for i in items}
        rows = []
        group = None
        for i in by_food_group(items):
            if not i["active"] or i.get("part_of"):
                continue  # parts of a meal are offered under their meal
            if food_group(i) != group:
                group = food_group(i)
                rows.append(ui.div(FOOD_GROUPS[group], class_="small fw-semibold text-muted" + (" mt-2" if rows else "")))
            rows.append(ui.tags.button(i["name"], type="button", class_="btn btn-outline-success btn-sm text-start",
                                       title=i.get("components") or "", onclick=click_js("food_quick", int(i["id"]))))
            parts = [(by_id[p["id"]], p) for p in i.get("parts", []) if p["id"] in by_id and by_id[p["id"]]["active"]]
            if parts:
                rows.append(ui.div(
                    ui.span("only:", class_="small text-muted me-1"),
                    *[ui.tags.button(part_label(ref), type="button", class_="btn btn-link btn-sm p-0 me-2 text-success",
                                     title=p.get("components") or "",
                                     onclick=click_js("food_quick", {"item": int(p["id"]), "amount": ref.get("amount") or 1}))
                      for p, ref in parts],
                    class_="ps-2 mb-1"))
        return ui.div(*rows, class_="d-grid gap-1")

    @reactive.effect
    @reactive.event(input.food_quick)
    def quick_log_food():
        value = input.food_quick()["value"]  # an item id, or {item, amount} for a part of a meal
        body = {"item_id": int(value["item"]), "amount": value["amount"]} if isinstance(value, dict) else {"item_id": int(value)}
        ok, result = api.food_request("POST", "/entries", body)
        if not ok:
            food_quick_message.set((f"Not saved: {result}", None))
            return
        when = "" if result["day"] == current_day().isoformat() else f" ({short_day(date.fromisoformat(result['day']), current_day())})"
        amount = food_amount(result)
        what = f"{result['name']} ({amount})" if amount else result["name"]
        caffeine = f" Caffeine +{result['caffeine_mg']:g} mg." if result.get("caffeine_mg") else ""
        food_quick_message.set((f"Logged {what} at {result['time']}{when}.{caffeine}", result["id"]))
        food_changed()

    @output
    @render.ui
    def food_quick_status():
        message = food_quick_message()
        if not message:
            return None
        text, entry_id = message
        return ui.div(text, " ", ui.input_action_link("food_undo", "Undo") if entry_id else None,
                      class_="small mt-1")

    @reactive.effect
    @reactive.event(input.food_undo)
    def undo_quick_log():
        message = food_quick_message()
        if message and message[1]:
            api.food_request("DELETE", f"/entries/{message[1]}")
            food_quick_message.set(("Removed again.", None))
            food_changed()

    def food_selection(item_value: str, free_text: str) -> Dict[str, Any]:
        if item_value == FOOD_FREE:
            return {"item_id": None, "free_text": (free_text or "").strip() or None}
        return {"item_id": int(item_value), "free_text": None}

    @reactive.effect
    @reactive.event(input.food_log)
    def log_food():
        body = food_selection(input.food_item(), input.food_free_text())
        if body["item_id"] is None and not body["free_text"]:
            food_log_message.set("Type what you ate first.")
            return
        if body["item_id"] is None:
            body.pop("item_id")
        else:
            body.pop("free_text")
        body["amount"] = input.food_amount() or 1
        body["notes"] = (input.food_notes() or "").strip() or None
        time_text = (input.food_time() or "").strip()
        day = input.food_day()
        if day and not (day == food_today() and not time_text):
            body["day"] = day.isoformat()  # else: the API takes now (before 04:00: yesterday)
        body["time"] = time_text or None
        ok, result = api.food_request("POST", "/entries", body)
        if not ok:
            food_log_message.set(f"Not saved: {result}")
            return
        food_log_message.set(f"Logged {result['name']} for {short_day(date.fromisoformat(result['day']), current_day())}"
                             + (f" at {result['time']}" if result.get("time") else "") + "."
                             + (f" Caffeine +{result['caffeine_mg']:g} mg." if result.get("caffeine_mg") else ""))
        ui.update_text("food_free_text", value="")
        ui.update_text("food_notes", value="")
        ui.update_text("food_time", value="")
        ui.update_numeric("food_amount", value=1)
        food_changed()

    @output
    @render.text
    def food_log_status():
        return food_log_message()

    @output
    @render.ui
    def food_item_list():
        items = food_items_all()
        if items is None:
            return ui.p("API not reachable", class_="text-danger")
        rows = []
        for i in items:
            kcal, protein = i.get("kcal_per_unit"), i.get("protein_per_unit")
            facts = [f"per {i['unit']}"] + [x for x in (f"{kcal:g} kcal" if kcal is not None else "",
                                                       f"{protein:g} g protein" if protein is not None else "",
                                                       f"{i['caffeine_mg']:g} mg caffeine" if i.get("caffeine_mg") else "",
                                                       f"{i['fluid_ml']:g} ml" + (" water" if i.get("water") else "")
                                                       if i.get("fluid_ml") else "") if x]
            if i.get("parts") and i.get("kcal") is None and kcal is not None:
                facts.append("from the parts")
            rows.append(ui.div(
                ui.div(
                    ui.div(ui.span(i["name"], style="font-weight: 500;" if i["active"] else "color: #888;"),
                           ui.span(" (hidden)", class_="small text-muted") if not i["active"] else None,
                           ui.span(f" · logged {i['entries']}×", class_="small text-muted")),
                    ui.div("= " + " + ".join(part_label(x) for x in i["parts"]), class_="small text-secondary")
                    if i.get("parts") else None,
                    ui.div(i["components"], class_="small text-secondary") if i.get("components") else None,
                    ui.div("part of: " + ", ".join(i["part_of"]), class_="small text-muted") if i.get("part_of") else None,
                    # The product text is long research notes: folded away, so the list stays short
                    ui.tags.details(ui.tags.summary("product and sources", class_="small text-muted"),
                                    ui.div(i["manufacturers"], class_="small text-muted fst-italic"))
                    if i.get("manufacturers") else None,
                    ui.div(", ".join(facts), class_="small text-muted")
                    if len(facts) > 1 or i["unit"] not in ("portion", "drink") else None,
                    class_="flex-grow-1",
                ),
                ui.tags.button("Edit", class_="btn btn-sm btn-outline-secondary flex-shrink-0",
                               onclick=click_js("food_item_edit", int(i["id"]))),
                class_="d-flex align-items-start gap-2 py-2 border-bottom",
            ))
        return ui.div(*rows) if rows else ui.p("No foods yet.", class_="text-muted")

    def show_food_item_dialog(item: Dict[str, Any]) -> None:
        food_item_editing.set(item)
        food_edit_message.set("")
        chosen = [str(x["id"]) for x in item.get("parts", [])]
        # Hidden foods are not offered as new parts, but a meal's current parts stay selectable:
        # else saving the meal would silently drop a hidden part
        simple = {str(i["id"]): i["name"] + ("" if i["active"] else " (hidden)") for i in food_items_all() or []
                  if not i.get("parts") and i["id"] != item.get("id") and (i["active"] or str(i["id"]) in chosen)}
        ui.modal_show(ui.modal(
            ui.input_text("fi_name", "Name:", value=item.get("name", ""), width="100%"),
            ui.input_selectize("fi_parts", "Made of (makes it a meal; each part can also be logged alone):",
                               choices=simple, selected=chosen, multiple=True, width="100%",
                               options={"placeholder": "no parts: a simple food", "plugins": ["remove_button"]})
            if not item.get("part_of") else ui.p("Part of: " + ", ".join(item["part_of"]), class_="small text-muted"),
            ui.input_text_area("fi_components", "What is in it / how it is cooked:",
                               value=item.get("components") or "", rows=3, width="100%"),
            ui.input_text_area("fi_manufacturers", "Products / manufacturers:",
                               value=item.get("manufacturers") or "", rows=2, width="100%"),
            ui.layout_columns(
                ui.input_text("fi_unit", "Unit:", value=item.get("unit", "portion")),
                ui.input_numeric("fi_kcal", "kcal per unit:", value=item.get("kcal"), min=0),
                ui.input_numeric("fi_protein", "Protein (g) per unit:", value=item.get("protein_g"), min=0),
                ui.input_numeric("fi_caffeine", "Caffeine (mg) per unit:", value=item.get("caffeine_mg"), min=0, max=1000),
                col_widths=[3, 3, 3, 3],
            ),
            ui.layout_columns(
                ui.input_numeric("fi_fluid", "Drink: ml per unit:", value=item.get("fluid_ml"), min=0, max=5000),
                ui.input_checkbox("fi_water", "Plain water", value=bool(item.get("water"))),
                col_widths=[3, 9],
            ),
            ui.input_checkbox("fi_active", "Show in the list for logging", value=item.get("active", True)),
            ui.p("Drinks: a food with ml per unit counts for the daily fluid_litres, plain water also for "
                 "water_litres (both in the Charts tab). ", "Caffeine: logging this food adds it to the daily caffeine counter (and editing or deleting the "
                 "entry takes it out again). ", "kcal/protein of a meal: leave empty to add up its parts. Foods are not deleted "
                 "(old entries keep pointing to them); hide them instead.", class_="text-muted small"),
            ui.output_text("food_item_status"),
            title="Edit food" if item.get("id") else "Add food",
            footer=ui.div(ui.modal_button("Cancel"),
                          ui.input_action_button("food_item_save", "Save", class_="btn-primary"),
                          class_="d-flex gap-2"),
            size="l",
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.food_item_new)
    def new_food_item():
        show_food_item_dialog({})

    @reactive.effect
    @reactive.event(input.food_item_edit)
    def edit_food_item():
        item_id = int(input.food_item_edit()["value"])
        item = next((i for i in food_items_all() or [] if i["id"] == item_id), None)
        if item is not None:
            show_food_item_dialog(item)

    @reactive.effect
    @reactive.event(input.food_item_save)
    def save_food_item():
        item = food_item_editing()
        if item is None:
            return
        body = {
            "name": (input.fi_name() or "").strip(),
            "components": (input.fi_components() or "").strip() or None,
            "manufacturers": (input.fi_manufacturers() or "").strip() or None,
            "unit": (input.fi_unit() or "").strip() or "portion",
            "kcal": input.fi_kcal(),
            "protein_g": input.fi_protein(),
            "caffeine_mg": input.fi_caffeine() or None,
            "fluid_ml": input.fi_fluid() or None,
            "water": bool(input.fi_water()),
            "active": bool(input.fi_active()),
        }
        if not item.get("part_of"):
            body["part_ids"] = [int(x) for x in input.fi_parts() or []]
        if not body["name"]:
            food_edit_message.set("Enter a name first.")
            return
        ok, result = (api.food_request("PATCH", f"/items/{item['id']}", body) if item.get("id")
                      else api.food_request("POST", "/items", body))
        if not ok:
            food_edit_message.set(f"Not saved: {result}")
            return
        ui.modal_remove()
        food_item_editing.set(None)
        food_changed()

    @output
    @render.text
    def food_item_status():
        return food_edit_message()

    @reactive.calc
    def food_results():
        food_version()
        reactive.invalidate_later(900)
        period = input.food_period()
        today = food_today()
        params: Dict[str, Any] = {"q": (input.food_search() or "").strip() or None, "limit": 2000}
        if period != "any":
            start, end = task_period_range(period, today, input.food_range())
            params.update({"start": start.isoformat() if start else None, "end": end.isoformat() if end else None})
        chosen = input.food_filter_item()
        if chosen == FOOD_FREE:
            params["free_text_only"] = "true"
        elif chosen:
            params.update(item_id=int(chosen), include_meals="true")  # a part: also the meals with it
        ok, result = api.food_request("GET", "/entries", params=params)
        return result if ok else {"error": result}

    @output
    @render.text
    def food_list_title():
        result = food_results()
        if not result or "error" in result:
            return "Eaten"
        n = result["total"]
        return f"Eaten: {n} entr{'ies' if n != 1 else 'y'}"

    @output
    @render.ui
    def food_entry_list():
        result = food_results()
        if "error" in result:
            return ui.p(result["error"], class_="text-danger")
        entries = result["entries"]
        if not entries:
            return ui.p("Nothing logged in this timeframe.", class_="text-muted")
        today = food_today()
        blocks: List[Any] = []
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for e in entries:
            by_day.setdefault(e["day"], []).append(e)
        for day_text, day_entries in by_day.items():
            day = date.fromisoformat(day_text)
            known = [e["kcal"] for e in day_entries if e.get("kcal") is not None]
            label = short_day(day, today)
            if label in ("today", "yesterday", "tomorrow"):
                label = f"{label.capitalize()} · {WEEKDAYS[day.weekday()]} {day.day:02d}.{day.month:02d}."
            total = ""
            if known:
                total = f"{sum(known):g} kcal"
                if len(known) < len(day_entries):
                    total += f" + {len(day_entries) - len(known)} without kcal"
            fluid_ml = sum(e["fluid_ml"] for e in day_entries if e.get("fluid_ml"))
            if fluid_ml:
                water_ml = sum(e["fluid_ml"] for e in day_entries if e.get("fluid_ml") and e.get("water"))
                drinks = f"{fluid_ml / 1000:.2f} l fluids" + (f" ({water_ml / 1000:.2f} l water)" if water_ml else "")
                total = f"{total} · {drinks}" if total else drinks
            blocks.append(ui.div(ui.h6(label, class_="mb-0 small fw-bold text-uppercase", style="color: #666;"),
                                 ui.span(total, class_="small text-muted"),
                                 class_="d-flex justify-content-between align-items-baseline mt-3 mb-1"))
            blocks.extend(food_entry_row(e) for e in day_entries)
        if result["total"] > len(entries):
            blocks.append(ui.p(f"Showing the newest {len(entries)} of {result['total']}.", class_="text-muted small mt-2"))
        return ui.div(*blocks)

    @reactive.effect
    @reactive.event(input.food_entry_edit)
    def open_food_entry_editor():
        ok, entry = api.food_request("GET", f"/entries/{int(input.food_entry_edit()['value'])}")
        if not ok:
            food_changed()
            return
        food_editing.set(entry)
        food_edit_message.set("")
        items = food_items_active()
        if entry.get("item_id") is not None and all(i["id"] != entry["item_id"] for i in items):
            items = items + [i for i in food_items_all() or [] if i["id"] == entry["item_id"]]  # a hidden food
        choices = food_choices(items)
        ui.modal_show(ui.modal(
            ui.input_select("fe_item", "Food:", choices=choices, width="100%",
                            selected=str(entry["item_id"]) if entry.get("item_id") is not None else FOOD_FREE),
            ui.panel_conditional(
                f"input.fe_item === '{FOOD_FREE}'",
                ui.input_text("fe_free_text", None, value=entry.get("free_text") or "", width="100%",
                              placeholder="What did you eat?"),
            ),
            ui.layout_columns(
                ui.input_numeric("fe_amount", "Amount:", value=entry.get("amount") or 1, min=0.25, max=50, step=0.5),
                ui.input_date("fe_day", "Day:", value=entry["day"], weekstart=1),
                ui.input_text("fe_time", "Time:", value=entry.get("time") or "", placeholder="HH:MM"),
                col_widths=[4, 4, 4],
            ),
            ui.input_text("fe_notes", "Notes:", value=entry.get("notes") or "", width="100%"),
            ui.output_text("food_entry_status"),
            title="Edit entry",
            footer=ui.div(
                ui.input_action_button("food_entry_delete", "Delete", class_="btn-outline-danger me-auto"),
                ui.modal_button("Cancel"),
                ui.input_action_button("food_entry_save", "Save", class_="btn-primary"),
                class_="d-flex w-100 gap-2",
            ),
            size="l",
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.food_entry_save)
    def save_food_entry():
        entry = food_editing()
        if entry is None:
            return
        body = food_selection(input.fe_item(), input.fe_free_text())
        if body["item_id"] is None and not body["free_text"]:
            food_edit_message.set("Type what you ate, or choose a food.")
            return
        body.update({
            "amount": input.fe_amount() or 1,
            "day": input.fe_day().isoformat() if input.fe_day() else entry["day"],
            "time": (input.fe_time() or "").strip() or None,
            "notes": (input.fe_notes() or "").strip() or None,
        })
        ok, result = api.food_request("PATCH", f"/entries/{entry['id']}", body)
        if not ok:
            food_edit_message.set(f"Not saved: {result}")
            return
        ui.modal_remove()
        food_editing.set(None)
        food_changed()

    @output
    @render.text
    def food_entry_status():
        return food_edit_message()

    @reactive.effect
    @reactive.event(input.food_entry_delete)
    def ask_delete_food_entry():
        entry = food_editing()
        if entry is None:
            return
        ui.modal_show(ui.modal(
            ui.p("Delete ", ui.tags.strong(entry["name"]), f" ({entry['day']}" +
                 (f" {entry['time']}" if entry.get("time") else "") + ")?"),
            title="Delete entry",
            footer=ui.div(ui.modal_button("Cancel"),
                          ui.input_action_button("food_entry_delete_confirm", "Delete", class_="btn-danger"),
                          class_="d-flex gap-2"),
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.food_entry_delete_confirm)
    def delete_food_entry():
        entry = food_editing()
        if entry is not None:
            api.food_request("DELETE", f"/entries/{entry['id']}")
        ui.modal_remove()
        food_editing.set(None)
        food_changed()

    # Symptoms tab

    sym_version = reactive.value(0)  # raised after every change: reloads names and entries
    sym_log_message = reactive.value("")
    sym_edit_message = reactive.value("")
    sym_editing = reactive.value(None)  # the entry (dict) in the edit dialog

    def sym_changed() -> None:
        sym_version.set(sym_version() + 1)

    @reactive.calc
    def sym_names():
        sym_version()
        ok, result = api.symptoms_request("GET", "/names")
        return result["names"] if ok else []

    @reactive.effect
    def update_sym_filter():
        names = sym_names()
        with reactive.isolate():
            chosen = input.sym_filter_name()
        filters = {"": "all symptoms", **{n["name"]: n["name"] for n in names}}
        ui.update_select("sym_filter_name", choices=filters, selected=chosen if chosen in filters else "")

    @output
    @render.ui
    def sym_name_buttons():
        names = sym_names()[:8]
        if not names:
            return None
        return ui.div(*[ui.tags.button(n["name"], class_="btn btn-sm btn-outline-secondary",
                                       onclick=click_js("sym_pick_name", n["name"])) for n in names],
                      class_="d-flex flex-wrap gap-1 mb-2")

    @reactive.effect
    @reactive.event(input.sym_pick_name)
    def pick_sym_name():
        ui.update_text("sym_name", value=input.sym_pick_name()["value"])

    @reactive.effect
    @reactive.event(input.sym_log)
    def log_symptom():
        name = " ".join((input.sym_name() or "").split())
        if not name:
            sym_log_message.set("Type the symptom first.")
            return
        body: Dict[str, Any] = {"name": name, "notes": (input.sym_notes() or "").strip() or None,
                                "severity": int(input.sym_severity()) if input.sym_severity() else None}
        time_text = (input.sym_time() or "").strip()
        day = input.sym_day()
        if day and not (day == date.today() and not time_text):
            body["day"] = day.isoformat()  # else: the API takes now
        body["time"] = time_text or None
        body["end_time"] = (input.sym_end_time() or "").strip() or None
        ok, result = api.symptoms_request("POST", "/entries", body)
        if not ok:
            sym_log_message.set(f"Not saved: {result}")
            return
        sym_log_message.set(f"Logged {result['name']} for {short_day(date.fromisoformat(result['day']), date.today())}"
                            + (f", {sym_span(result, date.today())}" if result.get("time") else "") + ".")
        for field in ("sym_name", "sym_notes", "sym_time", "sym_end_time"):
            ui.update_text(field, value="")
        ui.update_select("sym_severity", selected="")
        sym_changed()

    @output
    @render.text
    def sym_log_status():
        return sym_log_message()

    @reactive.calc
    def sym_results():
        sym_version()
        reactive.invalidate_later(900)
        period = input.sym_period()
        params: Dict[str, Any] = {"q": (input.sym_search() or "").strip() or None, "limit": 2000,
                                  "name": input.sym_filter_name() or None}
        if period != "any":
            start, end = task_period_range(period, date.today(), input.sym_range())
            params.update({"start": start.isoformat() if start else None, "end": end.isoformat() if end else None})
        ok, result = api.symptoms_request("GET", "/entries", params=params)
        return result if ok else {"error": result}

    @output
    @render.text
    def sym_list_title():
        result = sym_results()
        if not result or "error" in result:
            return "Symptoms"
        n = result["total"]
        ongoing = sum(1 for e in result["entries"] if e["ongoing"])
        return f"Symptoms: {n} entr{'ies' if n != 1 else 'y'}" + (f", {ongoing} ongoing" if ongoing else "")

    @output
    @render.ui
    def sym_entry_list():
        result = sym_results()
        if "error" in result:
            return ui.p(result["error"], class_="text-danger")
        entries = result["entries"]
        if not entries:
            return ui.p("No symptoms in this timeframe.", class_="text-muted")
        today = date.today()
        blocks: List[Any] = []
        ongoing = [e for e in entries if e["ongoing"]]
        if ongoing:  # still going on: on top, so they are easy to end
            blocks.append(ui.h6("Going on now", class_="mt-3 mb-1 small fw-bold text-uppercase", style="color: #b8860b;"))
            blocks.extend(sym_entry_row(e, today) for e in ongoing)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for e in entries:
            if not e["ongoing"]:
                by_day.setdefault(e["day"], []).append(e)
        for day_text, day_entries in by_day.items():
            day = date.fromisoformat(day_text)
            label = short_day(day, today)
            if label in ("today", "yesterday", "tomorrow"):
                label = f"{label.capitalize()} · {WEEKDAYS[day.weekday()]} {day.day:02d}.{day.month:02d}."
            blocks.append(ui.h6(label, class_="mt-3 mb-1 small fw-bold text-uppercase", style="color: #666;"))
            blocks.extend(sym_entry_row(e, today) for e in day_entries)
        if result["total"] > len(entries):
            blocks.append(ui.p(f"Showing the newest {len(entries)} of {result['total']}.", class_="text-muted small mt-2"))
        return ui.div(*blocks)

    @reactive.effect
    @reactive.event(input.sym_end_now)
    def end_symptom_now():
        now = datetime.now()
        ok, result = api.symptoms_request("PATCH", f"/entries/{int(input.sym_end_now()['value'])}",
                                          {"end_day": now.date().isoformat(), "end_time": now.strftime("%H:%M")})
        if not ok:
            sym_log_message.set(f"Not ended: {result}")
        sym_changed()

    @reactive.effect
    @reactive.event(input.sym_entry_edit)
    def open_sym_editor():
        ok, entry = api.symptoms_request("GET", f"/entries/{int(input.sym_entry_edit()['value'])}")
        if not ok:
            sym_changed()
            return
        sym_editing.set(entry)
        sym_edit_message.set("")
        ui.modal_show(ui.modal(
            ui.layout_columns(
                ui.input_text("se_name", "Symptom:", value=entry["name"], width="100%"),
                ui.input_select("se_severity", "Severity (1-10):", choices=SYM_SEVERITY,
                                selected=str(entry["severity"]) if entry.get("severity") else ""),
                col_widths=[8, 4],
            ),
            ui.layout_columns(
                ui.input_date("se_day", "Start day:", value=entry["day"], weekstart=1),
                ui.input_text("se_time", "Start:", value=entry.get("time") or "", placeholder="HH:MM"),
                col_widths=[6, 6],
            ),
            ui.input_checkbox("se_ongoing", "Still going on", value=entry["ongoing"]),
            ui.panel_conditional(
                "!input.se_ongoing",
                ui.layout_columns(
                    ui.input_date("se_end_day", "End day:", value=entry.get("end_day") or date.today(), weekstart=1),
                    ui.input_text("se_end_time", "End:", value=entry.get("end_time") or "", placeholder="HH:MM"),
                    col_widths=[6, 6],
                ),
            ),
            ui.input_text("se_notes", "Notes:", value=entry.get("notes") or "", width="100%"),
            ui.output_text("sym_entry_status"),
            title="Edit symptom",
            footer=ui.div(
                ui.input_action_button("sym_entry_delete", "Delete", class_="btn-outline-danger me-auto"),
                ui.modal_button("Cancel"),
                ui.input_action_button("sym_entry_save", "Save", class_="btn-primary"),
                class_="d-flex w-100 gap-2",
            ),
            size="l",
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.sym_entry_save)
    def save_sym_entry():
        entry = sym_editing()
        if entry is None:
            return
        name = " ".join((input.se_name() or "").split())
        if not name:
            sym_edit_message.set("Type the symptom.")
            return
        body: Dict[str, Any] = {
            "name": name,
            "severity": int(input.se_severity()) if input.se_severity() else None,
            "day": input.se_day().isoformat() if input.se_day() else entry["day"],
            "time": (input.se_time() or "").strip() or None,
            "notes": (input.se_notes() or "").strip() or None,
        }
        if input.se_ongoing():
            body.update(end_day=None, end_time=None)
        else:
            end_day = input.se_end_day()
            body.update(end_day=end_day.isoformat() if end_day else body["day"],
                        end_time=(input.se_end_time() or "").strip() or None)
        ok, result = api.symptoms_request("PATCH", f"/entries/{entry['id']}", body)
        if not ok:
            sym_edit_message.set(f"Not saved: {result}")
            return
        ui.modal_remove()
        sym_editing.set(None)
        sym_changed()

    @output
    @render.text
    def sym_entry_status():
        return sym_edit_message()

    @reactive.effect
    @reactive.event(input.sym_entry_delete)
    def ask_delete_sym_entry():
        entry = sym_editing()
        if entry is None:
            return
        ui.modal_show(ui.modal(
            ui.p("Delete ", ui.tags.strong(entry["name"]), f" ({entry['day']}" +
                 (f" {entry['time']}" if entry.get("time") else "") + ")?"),
            title="Delete symptom",
            footer=ui.div(ui.modal_button("Cancel"),
                          ui.input_action_button("sym_entry_delete_confirm", "Delete", class_="btn-danger"),
                          class_="d-flex gap-2"),
            easy_close=True,
        ))

    @reactive.effect
    @reactive.event(input.sym_entry_delete_confirm)
    def delete_sym_entry():
        entry = sym_editing()
        if entry is not None:
            api.symptoms_request("DELETE", f"/entries/{entry['id']}")
        ui.modal_remove()
        sym_editing.set(None)
        sym_changed()

    # Car tab

    @reactive.calc
    def car_data():
        """Readings, trips and the daily values of the chosen timeframe; reloaded every 10 minutes."""
        reactive.invalidate_later(600)
        days = int(input.car_timeframe())
        readings = api.get_car("readings", days=days)
        trips = api.get_car("trips", days=days)
        if readings is None or trips is None:
            return None
        readings, trips = readings["readings"], trips["trips"]
        end = current_day()
        if days:
            start = end - timedelta(days=days - 1)
        else:
            known = [car_day(r["reported_at"] or r["polled_at"]) for r in readings] + \
                    [car_day(t["started_at"]) for t in trips]
            start = min(known) if known else end - timedelta(days=29)
        ids = {dt["name"]: dt["id"] for dt in api.get_data_types()}
        distance = {date.fromisoformat(e["date"]): e["value"]
                    for e in api.get_scalar_entries_range(ids["car_distance"], start, end)
                    if e.get("value") is not None} if "car_distance" in ids else {}
        charged = {date.fromisoformat(e["date"]): e["completed"]
                   for e in api.get_task_entries_range(ids["car_charged"], start, end)} if "car_charged" in ids else {}
        return {"readings": readings, "trips": trips, "distance": distance, "charged": charged,
                "start": start, "end": end}

    @output
    @render.ui
    def car_status():
        reactive.invalidate_later(600)
        status = api.get_car("status")
        if status is None:
            return ui.p("API not reachable", class_="text-danger")
        latest = status.get("latest")
        parts = []
        if not status.get("collecting"):
            parts.append(ui.p("No Pleos key (pleos_cred.json): the car is not polled.", class_="text-warning small"))
        if not latest:
            return ui.div(*parts, ui.p("No readings yet.", class_="text-muted"))
        if latest.get("state_of_charge") is not None:
            parts.append(ui.div(f"{latest['state_of_charge']:.0f} %", style="font-size: 2.2rem; font-weight: 600;",
                                class_="lh-1"))
        plug = {"connected": "plugged in", "disconnected": "not plugged in"}.get(latest.get("plugin"), latest.get("plugin") or "")
        charging = ""
        if latest.get("charging"):
            charging = "charging"
            if latest.get("remain_time"):
                charging += f", {latest['remain_time'] // 60}:{latest['remain_time'] % 60:02d} h to target"
        parts.append(ui.div(" · ".join(x for x in [plug, charging] if x), class_="mb-2"))
        if latest.get("odometer") is not None:
            parts.append(ui.div(f"Odometer: {latest['odometer']:,.0f} km".replace(",", ".")))
        if latest.get("reported_at"):
            reported = _local(latest["reported_at"])
            hours = (datetime.now() - reported).total_seconds() / 3600
            age = f"{hours * 60:.0f} min ago" if hours < 1 else f"{hours:.0f} h ago" if hours < 48 else f"{hours / 24:.0f} days ago"
            parts.append(ui.div(f"Reported {reported.strftime('%a %d.%m. %H:%M')} ({age})", class_="small text-muted"))
        trip = status.get("last_trip")
        if trip:
            km = f", {trip['distance_km']:.1f} km" if trip.get("distance_km") is not None else ""
            parts.append(ui.div(f"Last trip {_local(trip['started_at']).strftime('%a %d.%m. %H:%M')}{km}",
                                class_="small text-muted"))
        return ui.div(*parts)

    @output
    @render_widget
    def car_chart():
        data = car_data()
        if data is None:
            return go.Figure().add_annotation(text="API not reachable", showarrow=False)
        return build_car_chart(data["readings"], data["distance"], data["charged"], data["start"], data["end"])

    @output
    @render.text
    def car_trips_title():
        data = car_data()
        if not data:
            return "Trips"
        km = sum(t.get("distance_km") or 0 for t in data["trips"])
        n = len(data["trips"])
        return f"Trips: {n}, {km:,.0f} km".replace(",", ".") if n else "Trips"

    @output
    @render.data_frame
    def car_trips_table():
        data = car_data()
        return render.DataGrid(car_trips_table_frame(data["trips"] if data else []), width="100%")

    # Viscose tab

    viscose_colors: Dict[str, str] = {}  # scenario -> color, kept while it stays selected

    @reactive.calc
    def viscose_benchmark():
        kovaaks_version()
        return api.get_kovaaks_benchmark()

    @output
    @render.text
    def viscose_status():
        return viscose_message()

    @output
    @render.ui
    def viscose_scenario_select():
        """Selection of the scenarios to plot over time, grouped by category."""
        benchmark = viscose_benchmark()
        if not benchmark:
            return ui.p("API not reachable.")
        groups: Dict[str, Dict[str, str]] = {}
        for s in benchmark:
            tries = f"{s['runs']} tries" if s["runs"] else "not played"
            groups.setdefault(s["category"], {})[s["name"]] = f"{s['subcategory']}: {s['name']} ({tries})"
        played = [s for s in benchmark if s.get("last_played")]
        selected = max(played, key=lambda s: s["last_played"])["name"] if played else benchmark[0]["name"]
        return ui.input_selectize(
            "viscose_scenarios", f"Scenarios (up to {len(KOVAAKS_COLORS)}):",
            choices=groups, selected=[selected], multiple=True,
            options={"maxItems": len(KOVAAKS_COLORS)},
        )

    @output
    @render_widget
    def viscose_chart():
        """The chosen scenarios over time."""
        kovaaks_version()
        selected = list(input.viscose_scenarios() or [])[:len(KOVAAKS_COLORS)]
        for name in list(viscose_colors):
            if name not in selected:
                del viscose_colors[name]
        for name in selected:
            if name not in viscose_colors:
                viscose_colors[name] = next(c for c in KOVAAKS_COLORS if c not in viscose_colors.values())
        played = {s["name"] for s in viscose_benchmark() if s["runs"]}
        if selected and not played & set(selected):
            return go.Figure().add_annotation(text="Not played yet: import the stats folder after playing",
                                              showarrow=False)
        return build_kovaaks_chart(selected, viscose_colors, input.viscose_value(), goals=kovaaks_goals())

    @output
    @render_widget
    def viscose_radar_chart():
        return build_viscose_radar(viscose_benchmark(), input.viscose_radar())

    @output
    @render_widget
    def viscose_days_chart():
        kovaaks_version()
        return build_viscose_days(api.get_kovaaks_benchmark_days())

    @output
    @render_widget
    def viscose_grid():
        benchmark = viscose_benchmark()
        if not benchmark:
            return go.Figure().add_annotation(text="API not reachable", showarrow=False)
        return build_viscose_grid(benchmark, input.viscose_value())

    @output
    @render.data_frame
    def viscose_overview():
        return render.DataGrid(viscose_table(viscose_benchmark()), width="100%")

    @output
    @render.text
    def delete_day_status():
        """Display delete day status message."""
        return delete_day_message()

    @output
    @render.text
    def ultrahuman_status():
        """Display Ultrahuman import status message."""
        return ultrahuman_message()
    
    @output
    @render.text
    def bulk_import_status():
        """Display bulk import status message."""
        return bulk_import_message()
    
    @output
    @render.text
    def save_status():
        """Display save status message."""
        return save_message()


# Create the app
app = App(app_ui, server)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050)