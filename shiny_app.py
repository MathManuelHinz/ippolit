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

import re
import requests
#from google_auth_oauthlib.flow import InstalledAppFlow # TODO: Add google health support
from datetime import date, timedelta
from typing import Dict, List, Optional, Any
import json

from shiny import App, ui, render, reactive, Inputs, Outputs, Session
from shiny.types import ImgData
import pandas as pd
import plotly.graph_objects as go
from shinywidgets import output_widget, render_widget




# API Configuration
API_BASE_URL = "http://localhost:8008/api/v1"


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


# Initialize API client
api = DataAPI()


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
                current = date.today()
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
                    value=date.today(),
                    min=date(2020, 1, 1),
                    max=date(2030, 12, 31)
                ),
                ui.hr(),
                ui.output_ui("tasks_ui"),
                ui.hr(),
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
    
    @reactive.effect
    def load_data_types():
        """Load available data types when app starts or refresh is clicked."""
        input.refresh_data()  # reactive dependency: re-run when refresh is clicked
        try:
            types = api.get_data_types()
            data_types.set(types)
        except Exception as e:
            print(f"Error loading data types: {e}")
            data_types.set([])
    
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
        boolean_types = [dt for dt in current_data_types if dt.get("data_kind") == "boolean"]
        weekday = selected_date.weekday()  # 0=Mon … 6=Sun
        is_monday = weekday == 0
        is_saturday = weekday == 5
        is_sunday = weekday == 6
        # First Sunday of the month: day number <= 7
        is_first_sunday = is_sunday and selected_date.day <= 7

        # Rules: task name (lowercase) -> condition under which it shows for new entries
        SCHEDULED = {
            "nails": is_monday,
            "clean bathroom": is_saturday,
            "clean sheets and dust of the work station": is_first_sunday,
            "weekly planning": is_sunday,
        }
        # "clean kitchen & dishes" and "daily planning" have no restriction (show every day)

        visible = []
        for dt in boolean_types:
            name = dt.get("name")
            has_existing = converted_tasks.get(name, {}).get("exists", False)
            condition = SCHEDULED.get(name.lower())
            if condition is not None and not condition and not has_existing:
                continue
            visible.append(dt)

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
        
        # Define which metrics are populated automatically via Ultrahuman
        ULTRAHUMAN_METRICS = {
            "sleep_hours", "sleep_hours_actual", "sleep_phase_rem",
            "sleep_phase_light", "sleep_phase_deep", "vo2_max", "temperature"
        }

        # Group data types by kind, separating automatic (Ultrahuman) scalars
        scalar_types = [dt for dt in current_data_types if dt.get("data_kind") == "scalar" and dt.get("name") not in ULTRAHUMAN_METRICS]
        auto_scalar_types = [dt for dt in current_data_types if dt.get("data_kind") == "scalar" and dt.get("name") in ULTRAHUMAN_METRICS]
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
        
        # Automatic values box (Ultrahuman metrics)
        if auto_scalar_types:
            auto_elements = [ui.h4("Automatic Values")]
            for dt in auto_scalar_types:
                name = dt.get("name")
                unit = dt.get("unit", "")
                current_value = converted_entries.get(name, {}).get("value")
                
                display_val = f"{current_value:.2f}" if current_value is not None else "—"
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
        
        AUTOMATIC_METRICS = {
            "sleep_hours", "sleep_hours_actual", "sleep_phase_rem",
            "sleep_phase_light", "sleep_phase_deep", "vo2_max", "temperature"
        }

        for dt in current_data_types:
            # Skip if not a proper dictionary  
            if not isinstance(dt, dict):
                continue
                
            name = dt.get("name")
            data_type_id = dt.get("id")
            kind = dt.get("data_kind")

            if name in AUTOMATIC_METRICS:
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
                    # Skip if this task is not shown for this date
                    weekday = target_date.weekday()
                    is_monday = weekday == 0
                    is_saturday = weekday == 5
                    is_sunday = weekday == 6
                    is_first_sunday = is_sunday and target_date.day <= 7
                    SCHEDULED = {
                        "nails": is_monday,
                        "clean bathroom": is_saturday,
                        "clean sheets and dust of the work station": is_first_sunday,
                        "weekly planning": is_sunday,
                    }
                    condition = SCHEDULED.get(name.lower())
                    current_tasks = daily_data().get("tasks", {})
                    has_existing = current_tasks.get(name, {}).get("exists", False)
                    if condition is not None and not condition and not has_existing:
                        continue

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
        types = data_types()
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
        types = data_types()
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

        end_date = date.today()
        start_date = date(2020, 1, 1) if days == 0 else end_date - timedelta(days=days - 1)

        plot_dates = []
        plot_values = []

        FILL_ZERO_SCALARS = {"shit_count"}
        FILL_ZERO_ARRAYS = {"caffeine", "pushups"}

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