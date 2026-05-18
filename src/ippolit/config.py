"""Configuration management for Ippolit application."""

import os
from pathlib import Path
from typing import Optional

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


class Settings(BaseSettings):
    """Main application settings combining all configuration."""
    
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    api: APISettings = Field(default_factory=APISettings)
    app: AppSettings = Field(default_factory=AppSettings)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False
    )


# Global settings instance
settings = Settings()