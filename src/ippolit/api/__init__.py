# API package - FastAPI routes and application

from .app import app, create_app
from . import dependencies
from . import routes

__all__ = ["app", "create_app", "dependencies", "routes"]