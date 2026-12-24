"""Main FastAPI application."""

import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .. import logsetup
from ..config import settings
from ..database import (
    car_db_manager, db_manager, kovaaks_db_manager, laundry_db_manager, printer_db_manager, vacuum_db_manager, notes_db_manager, tasks_db_manager, food_db_manager, symptoms_db_manager, timeseries_db_manager, doors_db_manager,
)
from ..services import DailyLayoutService, FoodService, KovaaksService, TaskService
from ..services.routine_service import RoutineService
from ..services.zero_fill_service import ZeroFillService
from ..utils import get_current_date
from .. import trmnl
from ..collectors import bambu, gcal, miele, mova, pleos, zigbee
from .routes import data_types, entries, daily, shiny_export, quick, timeseries, kovaaks, laundry, printer, vacuum, notes, tasks, car, food, symptoms, caffeine, doors, calendar


logger = logging.getLogger(__name__)

# Days back that get their daily default values, so days the PC was off are filled too
DAILY_DEFAULTS_LOOKBACK_DAYS = 7


def _fill_daily_defaults_hourly() -> None:
    """Write the daily default values (e.g. a daily medication = 1) and the zeros of zero-able values on tracked
    days (ZeroFillService) at startup and every hour after."""
    while True:
        try:
            today = get_current_date()
            with db_manager.session_factory() as db:
                written = DailyLayoutService(db).fill_daily_defaults(
                    today - timedelta(days=DAILY_DEFAULTS_LOOKBACK_DAYS), today)
            if written:
                logger.info("Daily defaults: %d values written", written)
            with db_manager.session_factory() as db:
                zeros = ZeroFillService(db).fill_due(datetime.now())
            for name, days in zeros.items():
                logger.info("Zero fill: %s = 0 on %s", name, ", ".join(d.isoformat() for d in days))
        except Exception:
            logger.exception("Daily defaults failed")
        time.sleep(3600)


# Seconds between runs of the routine tasks (expire yesterday's, create today's): a new day starts at 04:00
ROUTINE_INTERVAL = 60


def _run_routines_forever() -> None:
    """Keep the routine tasks (settings.tracking.routines) up to date."""
    while True:
        try:
            with tasks_db_manager.session_factory() as tasks_db, db_manager.session_factory() as db:
                done = RoutineService(tasks_db, db).run()
            for kind in ("expired", "created"):
                if done[kind]:
                    logger.info("Routines %s: %s", kind, ", ".join(done[kind]))
        except Exception:
            logger.exception("Routine tasks failed")
        time.sleep(ROUTINE_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=_run_routines_forever, name="routines", daemon=True).start()
    threading.Thread(target=_fill_daily_defaults_hourly, name="daily-defaults", daemon=True).start()
    threading.Thread(target=pleos.run_forever, name="car", daemon=True).start()
    threading.Thread(target=miele.run_forever, name="laundry", daemon=True).start()
    threading.Thread(target=miele.run_local_forever, name="laundry-local", daemon=True).start()
    threading.Thread(target=bambu.run_forever, name="printer", daemon=True).start()
    threading.Thread(target=mova.run_forever, name="vacuum", daemon=True).start()
    threading.Thread(target=zigbee.run_forever, name="doors", daemon=True).start()
    threading.Thread(target=gcal.run_forever, name="calendar", daemon=True).start()
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""

    # Messages of ippolit's own modules (uvicorn only sets up its own loggers);
    # INFO/WARNING to stdout, ERROR to stderr, so the journal marks only real errors
    logsetup.setup(settings.app.log_level, "%(levelname)s:     [%(name)s] %(message)s")

    app = FastAPI(
        title=settings.api.title,
        description=settings.api.description,
        version=settings.api.version,
        debug=settings.api.debug,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan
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
    app.include_router(quick.router, prefix="/api/v1")
    app.include_router(timeseries.router, prefix="/api/v1")
    app.include_router(kovaaks.router, prefix="/api/v1")
    app.include_router(laundry.router, prefix="/api/v1")
    app.include_router(printer.router, prefix="/api/v1")
    app.include_router(vacuum.router, prefix="/api/v1")
    app.include_router(notes.router, prefix="/api/v1")
    app.include_router(tasks.router, prefix="/api/v1")
    app.include_router(car.router, prefix="/api/v1")
    app.include_router(food.router, prefix="/api/v1")
    app.include_router(symptoms.router, prefix="/api/v1")
    app.include_router(caffeine.router, prefix="/api/v1")
    app.include_router(doors.router, prefix="/api/v1")
    app.include_router(calendar.router, prefix="/api/v1")
    # The TRMNL firmware expects /api/setup, /api/display and /api/log at the root
    app.include_router(trmnl.router)

    # The timeseries, KovaaK's, laundry, 3D printer, robot vacuum, car, tasks, food and symptoms databases are not managed by Alembic
    timeseries_db_manager.create_tables()
    kovaaks_db_manager.create_tables()
    laundry_db_manager.create_tables()
    laundry_added = laundry_db_manager.add_missing_columns()  # before the first query of them
    if laundry_added:
        logger.info("Laundry: added %s", ", ".join(laundry_added))
    printer_db_manager.create_tables()
    printer_db_manager.add_missing_columns()
    doors_db_manager.create_tables()
    doors_db_manager.add_missing_columns()
    vacuum_db_manager.create_tables()
    vacuum_db_manager.add_missing_columns()
    notes_db_manager.create_tables()
    notes_db_manager.add_missing_columns()
    car_db_manager.create_tables()
    tasks_db_manager.create_tables()
    tasks_added = tasks_db_manager.add_missing_columns()  # before the first query of the new columns
    if tasks_added:
        logger.info("Tasks: added %s", ", ".join(tasks_added))
    with tasks_db_manager.session_factory() as db:
        if TaskService(db).seed_default_tags():
            logger.info("Tasks: predefined tags created")
    with tasks_db_manager.session_factory() as tasks_db, db_manager.session_factory() as db:
        for change in RoutineService(tasks_db, db).ensure_counters():
            logger.info("Routines: counter %s", change)
    food_db_manager.create_tables()
    food_added = food_db_manager.add_missing_columns()  # before the first query of the new columns
    if food_added:
        logger.info("Food: added %s", ", ".join(food_added))
    with food_db_manager.session_factory() as db:
        if FoodService(db).seed_default_items():
            logger.info("Food: predefined foods created")
        elif FoodService(db).add_default_parts():
            logger.info("Food: meals are now made of parts (tofu, carrots, couscous, potatoes)")
        if FoodService(db).split_tofu_carrots():
            logger.info("Food: the part 'tofu & carrots' is now two parts, tofu and carrots")
        if FoodService(db).count_potatoes():
            logger.info("Food: potatoes are counted per potato now (the potato meal has 2)")
        if FoodService(db).count_carrots():
            logger.info("Food: carrots are counted per carrot now (the meals have 2)")
        if "food_items.caffeine_mg" in food_added and FoodService(db).set_default_caffeine():
            logger.info("Food: the Caffè Latte adds 95 mg to the caffeine counter when logged")
        if "food_items.fluid_ml" in food_added:
            fluids = FoodService(db).set_default_fluids()
            if fluids:
                logger.info("Food: drinks count for the daily litres (%s)", ", ".join(fluids))
        with db_manager.session_factory() as main_db:
            changed = FoodService(db, fluids=food.MainFluids(main_db)).sync_fluids()
            if changed:
                logger.info("Food: daily litres (water_litres, fluid_litres) updated on %d days", changed)
    symptoms_db_manager.create_tables()
    # New columns are filled from the stored stats files
    added = kovaaks_db_manager.add_missing_columns()
    if added:
        with kovaaks_db_manager.session_factory() as db:
            runs = KovaaksService(db).reparse_all()
        logger.info("KovaaK's: added %s, parsed %d runs again", ", ".join(added), runs)
    # Daily count of complete runs in the main database (e.g. after a change of the playlist)
    with kovaaks_db_manager.session_factory() as kovaaks_db, db_manager.session_factory() as main_db:
        changed = KovaaksService(kovaaks_db).write_daily_runs(main_db)
    if changed:
        logger.info("KovaaK's: complete runs written for %d days", changed)
    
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