"""Database connection and session management."""

from typing import Generator

from sqlalchemy import create_engine, Engine
from sqlalchemy.orm import sessionmaker, Session

from ..config import settings
from ..models import Base


class DatabaseManager:
    """Manages database connections and sessions."""
    
    def __init__(self, database_url: str | None = None, echo: bool | None = None):
        """
        Initialize database manager.
        
        Args:
            database_url: Database URL (defaults to config setting)
            echo: Whether to echo SQL queries (defaults to config setting)
        """
        self.database_url = database_url or settings.database.url
        self.echo = echo if echo is not None else settings.database.echo
        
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
        Base.metadata.create_all(bind=self.engine)
    
    def drop_tables(self) -> None:
        """Drop all database tables. Use with caution!"""
        Base.metadata.drop_all(bind=self.engine)


# Global database manager instance
db_manager = DatabaseManager()

# Convenience functions
get_db = db_manager.get_session
create_tables = db_manager.create_tables
drop_tables = db_manager.drop_tables