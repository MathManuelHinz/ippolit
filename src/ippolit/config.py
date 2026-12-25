"""Configuration management for Ippolit application."""

import os
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DatabaseSettings(BaseSettings):
    """Database configuration settings."""
    
    url: str = Field(
        default="sqlite:///./ippolit.db",
        description="Database URL (SQLite by default)"
    )
    echo: bool = Field(
        default=False,
        description="Enable SQL query logging"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_DB_")


class TimeseriesSettings(BaseSettings):
    """Timeseries (AirGradient) configuration settings."""

    url: str = Field(
        default="sqlite:///./timeseries.db",
        description="Timeseries database URL, kept separate from the main database"
    )
    poll_interval: float = Field(default=2.0, description="Seconds between polls of the monitors")
    flush_interval: float = Field(default=30.0, description="Seconds between writes to the database")
    inside_serial: str = Field(default="", description="Serial of the indoor monitor (set IPPOLIT_TS_INSIDE_SERIAL in .env)")
    outside_serial: str = Field(default="", description="Serial of the outdoor monitor (set IPPOLIT_TS_OUTSIDE_SERIAL in .env)")
    airgradient_token: Optional[str] = Field(
        default=None,
        description="AirGradient cloud API token, used to fill gaps on startup"
    )
    backfill_gap_seconds: float = Field(
        default=120.0,
        description="Minimum gap since the last stored point that triggers a cloud backfill"
    )
    backfill_initial_days: float = Field(
        default=10.0,
        description="How far back to backfill when a series has no data yet"
    )
    gap_check_interval: float = Field(
        default=3600.0,
        description="Seconds between checks for gaps in recent data that the cloud can fill"
    )
    gap_check_lookback: float = Field(
        default=3 * 3600.0,
        description="How many seconds back each gap check looks"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_TS_", env_file=".env", extra="ignore")


class KovaaksSettings(BaseSettings):
    """KovaaK's aim trainer configuration settings."""

    url: str = Field(
        default="sqlite:///./kovaaks.db",
        description="KovaaK's database URL, kept separate from the main database"
    )
    weekly_budget_min: int = Field(default=75, description="Minutes of practice planned per week (a ceiling as "
                                                         "much as a target), shown against the minutes played")
    session_gap_min: int = Field(default=10, description="A longer break between runs starts a new sitting")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_KOVAAKS_", env_file=".env", extra="ignore")


class PleosSettings(BaseSettings):
    """Car data from the Pleos Vehicle Data API (Hyundai, Kia, Genesis in Europe)."""

    url: str = Field(default="sqlite:///./car.db", description="Car database URL, kept separate from the main database")
    credentials_file: Path = Field(
        default=Path("pleos_cred.json"),
        description="JSON with client_id and client_secret from the Pleos Playground (My Vehicle Data API)"
    )
    brand: Optional[str] = Field(default=None, description="hyundai, kia or genesis; found out from the key if not set")
    vin: Optional[str] = Field(default=None, description="VIN of the car; the first car of the key if not set")
    poll_interval: float = Field(default=3600.0, description="Seconds between polls of the battery level")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_PLEOS_", env_file=".env", extra="ignore")


class MieleSettings(BaseSettings):
    """Miele appliances through the Miele 3rd Party API (cloud)."""

    url: str = Field(default="sqlite:///./laundry.db", description="Laundry database URL, kept separate from the main database")
    credentials_file: Path = Field(
        default=Path("miele_cred.json"),
        description="JSON with client_id and client_secret from developer.miele.com (Get involved)"
    )
    token_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "miele_token.json",
        description="Login token, written by --login and refreshed automatically"
    )
    redirect_port: int = Field(default=8765, description="Local port that receives the login in the browser")
    local_keys_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "miele_local.json",
        description="GroupID and GroupKey for talking to the appliances over the LAN, "
                    "written by `python -m ippolit.collectors.miele_local commission`"
    )
    language: str = Field(default="en", description="Language of the texts the API returns (e.g. en, de)")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_MIELE_", env_file=".env", extra="ignore")


class BambuSettings(BaseSettings):
    """Bambu Lab 3D printer, read over the local network (MQTT on the printer itself)."""

    url: str = Field(default="sqlite:///./printer.db", description="3D printer database URL, kept separate from the main database")
    config_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "bambu.json",
        description="Address, serial number and LAN access code of the printer, "
                    "written by `python -m ippolit.collectors.bambu setup`"
    )
    ca_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "bambu_ca.pem",
        description="Bambu Lab's certificate authorities, to check that the device at the "
                    "address really is a Bambu printer before the access code is sent"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_BAMBU_", env_file=".env", extra="ignore")


class MovaSettings(BaseSettings):
    """MOVA robot vacuum, read through the MOVAhome cloud (the robot has no local protocol)."""

    url: str = Field(default="sqlite:///./vacuum.db", description="Robot vacuum database URL, kept separate from the main database")
    config_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "mova.json",
        description="Login of the MOVAhome account (user name, hashed password, tokens), "
                    "written by `python -m ippolit.collectors.mova setup`"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_MOVA_", env_file=".env", extra="ignore")


class NotesSettings(BaseSettings):
    """Dictated notes (sent by the dictate tool) shown in the Notes tab."""

    url: str = Field(default="sqlite:///./notes.db", description="Notes database URL, kept separate from the main database")
    inbox: str = Field(default="./voice_inbox",
                       description="Folder for voice recordings uploaded from the website (e.g. the phone); "
                                   "the dictate tool on the PC picks them up, see voice/README.md there")
    max_audio_mb: int = Field(default=200, description="Largest recording the upload accepts")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_NOTES_", env_file=".env", extra="ignore")


class LlmSettings(BaseSettings):
    """The local language model (llama-server router of the local-llm-agent folder), used to
    write the summary when notes are merged. ippolit runs in the host network, so 127.0.0.1 is
    the PC itself."""

    url: str = Field(default="http://127.0.0.1:8080", description="Address of the model server (OpenAI-style API)")
    model: str = Field(default="mistral5-nano",
                       description="Model to ask when none is loaded; a loaded model is always used first, "
                                   "so nothing that runs is swapped out")
    timeout_s: int = Field(default=1800, description="How long a merge may wait for the model (loading included)")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_LLM_", env_file=".env", extra="ignore")


class CalendarSettings(BaseSettings):
    """Google Calendar, read-only through the calendar's secret iCal address."""

    config_file: Path = Field(
        default=Path.home() / ".config" / "ippolit" / "gcal.json",
        description='Holds {"address": "<secret iCal address>"}; whoever has the address can read the calendar'
    )
    cache_file: Path = Field(
        default=Path("./calendar.ics"),
        description="Last fetched copy of the calendar, so it still answers when Google is unreachable"
    )
    interval_min: int = Field(default=15, description="Minutes between fetches")
    stale_min: int = Field(default=90, description="The copy counts as out of date after this many minutes")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_CALENDAR_", env_file=".env", extra="ignore")


class ZigbeeSettings(BaseSettings):
    """Door sensors (Zigbee contact sensors), read from Zigbee2MQTT through the MQTT broker on
    this PC. Both run in their own podman containers, see zigbee/README.md."""

    url: str = Field(default="sqlite:///./doors.db", description="Door database URL, kept separate from the main database")
    mqtt_host: str = Field(default="127.0.0.1", description="MQTT broker that Zigbee2MQTT publishes to")
    mqtt_port: int = Field(default=1883)
    base_topic: str = Field(default="zigbee2mqtt", description="Zigbee2MQTT's mqtt.base_topic")
    enabled: bool = Field(default=True, description="Follow the broker while the API runs")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_ZIGBEE_", env_file=".env", extra="ignore")


class FoodSettings(BaseSettings):
    """Food log (what was eaten, from a list of foods or free text) shown in the Food tab."""

    url: str = Field(default="sqlite:///./food.db", description="Food database URL, kept separate from the main database")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_FOOD_", env_file=".env", extra="ignore")


class SymptomsSettings(BaseSettings):
    """Symptom log (health notes with start/end time and severity) shown in the Symptoms tab."""

    url: str = Field(default="sqlite:///./symptoms.db", description="Symptoms database URL, kept separate from the main database")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_SYMPTOMS_", env_file=".env", extra="ignore")


class TasksSettings(BaseSettings):
    """Tasks (to-dos with tags and dates) shown in the Tasks tab."""

    url: str = Field(default="sqlite:///./tasks.db", description="Tasks database URL, kept separate from the main database")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_TASKS_", env_file=".env", extra="ignore")


class GoogleHealthSettings(BaseSettings):
    """Google Health (Fitbit / Pixel Watch) sync settings."""

    config_dir: Path = Field(
        default=Path.home() / ".config" / "ippolit",
        description="Directory with the OAuth client (google_client_secret.json) and token"
    )
    sync_days: int = Field(
        default=14,
        # The scale's app (Withings via Health Connect) can pass a measurement on days later
        description="Daily values of this many days (including today) are read again on every sync"
    )
    heart_rate_initial_days: float = Field(
        default=30.0,
        description="How far back to fetch heart rate when the heart_rate timeseries is empty"
    )
    sync_wait: float = Field(
        default=10.0,
        description="Seconds a TRMNL refresh waits for the Google sync it starts before drawing the screen"
    )
    notice_delay_minutes: float = Field(
        default=60.0,
        description="The TRMNL screen shows 'Google not reachable' only after this long without a fully "
                    "successful sync ('Google login needed' is shown at once)"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_GOOGLE_", env_file=".env", extra="ignore")


class TrmnlSettings(BaseSettings):
    """TRMNL X screen settings (the device uses ippolit as its server)."""

    refresh_rate: int = Field(default=900, description="Seconds the device sleeps between screen updates")
    weight_days: int = Field(default=7, description="Finished days shown in the weight plot; the ongoing day (until 04:00) is left out")
    stale_minutes: float = Field(
        default=10.0,
        description="Air values older than this are shown grey with their time"
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_TRMNL_", env_file=".env", extra="ignore")


class APISettings(BaseSettings):
    """API server configuration settings."""
    
    host: str = Field(default="127.0.0.1", description="API host")
    port: int = Field(default=8008, description="API port")
    debug: bool = Field(default=True, description="Enable debug mode")
    title: str = Field(default="Ippolit API", description="API title")
    description: str = Field(
        default="Personal daily data tracking API",
        description="API description"
    )
    version: str = Field(default="0.1.0", description="API version")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_API_")


class AppSettings(BaseSettings):
    """Application configuration settings."""
    
    data_dir: Path = Field(
        default=Path.home() / ".ippolit",
        description="Application data directory"
    )
    log_level: str = Field(default="INFO", description="Logging level")
    timezone: str = Field(default="UTC", description="Default timezone")

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_")

    def __post_init__(self) -> None:
        """Ensure data directory exists."""
        self.data_dir.mkdir(exist_ok=True)


class TrackingSettings(BaseSettings):
    """Personal tracking rules that name the user's own variables. They live in .env (not in the
    repository), e.g. IPPOLIT_TRACKING_DAILY_DEFAULTS='{"my_medication": 1}'."""

    day_start_hour: int = Field(
        default=4, ge=0, le=23,
        description="Hour at which a tracking day starts (see ippolit.day): before it, it is still the day before"
    )
    daily_defaults: Dict[str, float] = Field(
        default_factory=dict,
        description="Scalars written with this value on every day without one (e.g. a daily medication)"
    )
    chart_zero_scalars: List[str] = Field(
        default_factory=lambda: ["shit_count"],
        description="Scalars the website charts as 0 on days without a value"
    )
    routines: List[Dict[str, str]] = Field(
        default_factory=list,
        description='Tasks created automatically, each with a yes/no counter of its name (see '
                    'ippolit.services.routine_service), e.g. '
                    '[{"counter": "plants", "title": "Water plants", "every": "daily"}]; every: daily or a weekday'
    )

    model_config = SettingsConfigDict(env_prefix="IPPOLIT_TRACKING_", env_file=".env", extra="ignore")


class Settings(BaseSettings):
    """Main application settings combining all configuration."""
    
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    timeseries: TimeseriesSettings = Field(default_factory=TimeseriesSettings)
    kovaaks: KovaaksSettings = Field(default_factory=KovaaksSettings)
    pleos: PleosSettings = Field(default_factory=PleosSettings)
    miele: MieleSettings = Field(default_factory=MieleSettings)
    bambu: BambuSettings = Field(default_factory=BambuSettings)
    mova: MovaSettings = Field(default_factory=MovaSettings)
    notes: NotesSettings = Field(default_factory=NotesSettings)
    llm: LlmSettings = Field(default_factory=LlmSettings)
    zigbee: ZigbeeSettings = Field(default_factory=ZigbeeSettings)
    calendar: CalendarSettings = Field(default_factory=CalendarSettings)
    tracking: TrackingSettings = Field(default_factory=TrackingSettings)
    tasks: TasksSettings = Field(default_factory=TasksSettings)
    food: FoodSettings = Field(default_factory=FoodSettings)
    symptoms: SymptomsSettings = Field(default_factory=SymptomsSettings)
    google: GoogleHealthSettings = Field(default_factory=GoogleHealthSettings)
    trmnl: TrmnlSettings = Field(default_factory=TrmnlSettings)
    api: APISettings = Field(default_factory=APISettings)
    app: AppSettings = Field(default_factory=AppSettings)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"  # .env also holds settings of the sub-settings (e.g. IPPOLIT_TS_*)
    )


# Global settings instance
settings = Settings()