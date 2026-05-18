"""Main FastAPI application."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..config import settings
from .routes import data_types, entries, daily, shiny_export


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    
    app = FastAPI(
        title=settings.api.title,
        description=settings.api.description,
        version=settings.api.version,
        debug=settings.api.debug,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json"
    )
    
    # Add CORS middleware for cross-origin requests (needed for Python Shiny integration)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # In production, specify allowed origins
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    # Include API routes
    app.include_router(data_types.router, prefix="/api/v1")
    app.include_router(entries.router, prefix="/api/v1")
    app.include_router(daily.router, prefix="/api/v1")
    app.include_router(shiny_export.router, prefix="/api/v1")
    
    @app.get("/")
    async def root():
        """Root endpoint with API information."""
        return {
            "message": "Ippolit Personal Data Tracking API",
            "version": settings.api.version,
            "docs_url": "/docs",
            "redoc_url": "/redoc",
            "api_base": "/api/v1"
        }
    
    @app.get("/health")
    async def health_check():
        """Simple health check endpoint."""
        return {
            "status": "healthy", 
            "version": settings.api.version
        }
    
    return app


# Create the FastAPI app instance
app = create_app()