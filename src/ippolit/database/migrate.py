"""Alembic migration management."""

import os
import sys
from pathlib import Path

from alembic.config import Config
from alembic import command

from ..config import settings


def get_alembic_config() -> Config:
    """Get Alembic configuration."""
    # Get project root (where alembic.ini should be)
    project_root = Path(__file__).parent.parent.parent.parent
    alembic_cfg_path = project_root / "alembic.ini"
    
    if not alembic_cfg_path.exists():
        raise FileNotFoundError(f"alembic.ini not found at {alembic_cfg_path}")
    
    # Create Alembic config
    config = Config(str(alembic_cfg_path))
    
    # Set database URL from settings
    config.set_main_option("sqlalchemy.url", settings.database.url)
    
    return config


def upgrade_database(revision: str = "head") -> None:
    """
    Run database migrations to upgrade to specified revision.
    
    Args:
        revision: Target revision (defaults to "head" for latest)
    """
    config = get_alembic_config()
    command.upgrade(config, revision)


def downgrade_database(revision: str) -> None:
    """
    Run database migrations to downgrade to specified revision.
    
    Args:
        revision: Target revision
    """
    config = get_alembic_config()
    command.downgrade(config, revision)


def create_migration(message: str, autogenerate: bool = True) -> None:
    """
    Create a new migration script.
    
    Args:
        message: Migration message/description
        autogenerate: Whether to auto-generate migration from model changes
    """
    config = get_alembic_config()
    command.revision(config, message=message, autogenerate=autogenerate)


def current_revision() -> str:
    """Get current database revision."""
    config = get_alembic_config()
    command.current(config)


def main() -> None:
    """Main CLI entry point for migration commands."""
    if len(sys.argv) < 2:
        print("Usage: ippolit-migrate <command> [args]")
        print("Commands: upgrade, downgrade, create, current")
        sys.exit(1)
    
    command_name = sys.argv[1]
    
    try:
        if command_name == "upgrade":
            revision = sys.argv[2] if len(sys.argv) > 2 else "head"
            upgrade_database(revision)
            print(f"Database upgraded to revision: {revision}")
        
        elif command_name == "downgrade":
            if len(sys.argv) < 3:
                print("Error: downgrade requires a revision argument")
                sys.exit(1)
            revision = sys.argv[2]
            downgrade_database(revision)
            print(f"Database downgraded to revision: {revision}")
        
        elif command_name == "create":
            if len(sys.argv) < 3:
                print("Error: create requires a message argument")
                sys.exit(1)
            message = " ".join(sys.argv[2:])
            create_migration(message)
            print(f"Created migration: {message}")
        
        elif command_name == "current":
            current_revision()
            
        else:
            print(f"Unknown command: {command_name}")
            sys.exit(1)
            
    except Exception as e:
        print(f"Migration error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()