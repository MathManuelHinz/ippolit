"""Database connection and session management."""

from typing import Generator

from sqlalchemy import create_engine, event, inspect, text, Engine, MetaData
from sqlalchemy.orm import sessionmaker, Session

from ..config import settings
from ..models import Base, CarBase, DoorsBase, FoodBase, KovaaksBase, LaundryBase, NotesBase, PrinterBase, SymptomsBase, TasksBase, TimeseriesBase, VacuumBase


class DatabaseManager:
    """Manages database connections and sessions."""
    
    def __init__(
        self,
        database_url: str | None = None,
        echo: bool | None = None,
        metadata: MetaData | None = None,
        sqlite_wal: bool = False,
    ):
        """
        Initialize database manager.
        
        Args:
            database_url: Database URL (defaults to config setting)
            echo: Whether to echo SQL queries (defaults to config setting)
            metadata: Table metadata for create/drop (defaults to the main models)
            sqlite_wal: Use SQLite WAL mode, so readers don't block a concurrent writer
        """
        self.database_url = database_url or settings.database.url
        self.echo = echo if echo is not None else settings.database.echo
        self.metadata = metadata if metadata is not None else Base.metadata
        self.sqlite_wal = sqlite_wal
        
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None
    
    @property
    def engine(self) -> Engine:
        """Get database engine, creating if necessary."""
        if self._engine is None:
            self._engine = create_engine(
                self.database_url,
                echo=self.echo,
                # SQLite-specific configurations
                connect_args={"check_same_thread": False} if "sqlite" in self.database_url else {},
            )
            if self.sqlite_wal and "sqlite" in self.database_url:
                @event.listens_for(self._engine, "connect")
                def _enable_wal(dbapi_connection, connection_record):
                    cursor = dbapi_connection.cursor()
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA busy_timeout=30000")
                    cursor.close()
        return self._engine
    
    @property 
    def session_factory(self) -> sessionmaker[Session]:
        """Get session factory, creating if necessary."""
        if self._session_factory is None:
            self._session_factory = sessionmaker(
                bind=self.engine,
                autocommit=False,
                autoflush=False,
            )
        return self._session_factory
    
    def get_session(self) -> Generator[Session, None, None]:
        """
        Get database session with automatic cleanup.
        
        Yields:
            Database session that will be automatically closed
        """
        session = self.session_factory()
        try:
            yield session
        finally:
            session.close()
    
    def create_tables(self) -> None:
        """Create all database tables."""
        self.metadata.create_all(bind=self.engine)
    
    def add_missing_columns(self) -> list[str]:
        """Add columns that are new in the models to existing tables (create_all only adds
        whole tables); returns the added columns as "table.column"."""
        inspector = inspect(self.engine)
        added = []
        with self.engine.begin() as connection:
            for table in self.metadata.sorted_tables:
                existing = {column["name"] for column in inspector.get_columns(table.name)}
                for column in table.columns:
                    if column.name not in existing:
                        column_type = column.type.compile(self.engine.dialect)
                        connection.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column_type}'))
                        added.append(f"{table.name}.{column.name}")
        return added

    def drop_tables(self) -> None:
        """Drop all database tables. Use with caution!"""
        self.metadata.drop_all(bind=self.engine)


# Global database manager instance
db_manager = DatabaseManager()

# Separate database for full-resolution timeseries data
timeseries_db_manager = DatabaseManager(
    settings.timeseries.url,
    metadata=TimeseriesBase.metadata,
    sqlite_wal=True,
)

# Separate database for KovaaK's aim trainer runs
kovaaks_db_manager = DatabaseManager(
    settings.kovaaks.url,
    metadata=KovaaksBase.metadata,
)

# Separate database for the car (Pleos Vehicle Data API)
car_db_manager = DatabaseManager(
    settings.pleos.url,
    metadata=CarBase.metadata,
)

# Separate database for the washer and dryer (Miele 3rd Party API)
laundry_db_manager = DatabaseManager(
    settings.miele.url,
    metadata=LaundryBase.metadata,
)

# Separate database for the 3D printer (Bambu Lab, read over the local network)
printer_db_manager = DatabaseManager(
    settings.bambu.url,
    metadata=PrinterBase.metadata,
)

# Separate database for the robot vacuum (MOVA, read through its cloud)
vacuum_db_manager = DatabaseManager(
    settings.mova.url,
    metadata=VacuumBase.metadata,
)

# Separate database for the dictated notes of the Notes tab
notes_db_manager = DatabaseManager(
    settings.notes.url,
    metadata=NotesBase.metadata,
)

# Separate database for the tasks of the Tasks tab
tasks_db_manager = DatabaseManager(
    settings.tasks.url,
    metadata=TasksBase.metadata,
)

# Separate database for the food log of the Food tab
food_db_manager = DatabaseManager(
    settings.food.url,
    metadata=FoodBase.metadata,
)

# Separate database for the symptom log of the Symptoms tab
symptoms_db_manager = DatabaseManager(
    settings.symptoms.url,
    metadata=SymptomsBase.metadata,
)

# Separate database for the door sensors (Zigbee2MQTT)
doors_db_manager = DatabaseManager(
    settings.zigbee.url,
    metadata=DoorsBase.metadata,
)

# Convenience functions
get_db = db_manager.get_session
create_tables = db_manager.create_tables
drop_tables = db_manager.drop_tables
get_timeseries_db = timeseries_db_manager.get_session
get_kovaaks_db = kovaaks_db_manager.get_session
get_laundry_db = laundry_db_manager.get_session
get_tasks_db = tasks_db_manager.get_session
get_notes_db = notes_db_manager.get_session
get_food_db = food_db_manager.get_session
get_symptoms_db = symptoms_db_manager.get_session
