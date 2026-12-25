"""Endpoints the TRMNL X firmware calls when ippolit is set as its server.

The device asks GET /api/display on every wake-up, downloads the image_url of
the answer, shows it and sleeps for refresh_rate seconds. Nothing goes through
trmnl.com. Protocol: https://docs.trmnl.com/go/diy/byos
"""

import hashlib
import logging
import threading
from collections import OrderedDict
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from ..collectors import google_health
from ..config import settings
from ..database import get_db, get_timeseries_db
from .screen import HEIGHT, WIDTH, gather, render

logger = logging.getLogger(__name__)

router = APIRouter(tags=["TRMNL"])

# Recently rendered screens by filename, so the device can download the one it was told about
KEEP_IMAGES = 5
_images: "OrderedDict[str, bytes]" = OrderedDict()
_images_lock = threading.Lock()


def _render(main_db: Session, timeseries_db: Session, width: int, height: int) -> str:
    png = render(gather(main_db, timeseries_db, notice=google_health.status.notice()), width, height)
    # The firmware caches images by filename, so it must change exactly when the image does
    filename = "ippolit-" + hashlib.sha1(png).hexdigest()[:12]
    with _images_lock:
        _images[filename] = png
        _images.move_to_end(filename)
        while len(_images) > KEEP_IMAGES:
            _images.popitem(last=False)
    return filename


def _size(width: Optional[int], height: Optional[int]) -> tuple[int, int]:
    """Screen size from the device headers, TRMNL X size if missing or implausible."""
    if width and height and 200 <= width <= 4000 and 200 <= height <= 4000:
        return width, height
    return WIDTH, HEIGHT


@router.get("/api/setup")
def setup(id: Optional[str] = Header(None), model: Optional[str] = Header(None)) -> dict:
    """First call after WiFi setup; hands out the key the device sends from then on."""
    logger.info("TRMNL device %s (model %s) set up", id, model)
    return {
        "status": 200,
        "api_key": "ippolit",
        "friendly_id": "IPPOLIT",
        "image_url": None,
        "message": "Connected to ippolit",
    }


@router.get("/api/display")
def display(
    request: Request,
    width: Optional[int] = Header(None),
    height: Optional[int] = Header(None),
    main_db: Session = Depends(get_db),
    timeseries_db: Session = Depends(get_timeseries_db),
) -> dict:
    """Sync Google Health, render the screen and tell the device where to get it."""
    # A slow sync (e.g. the first heart rate download) goes on in the background,
    # its data then shows on the next refresh
    sync = google_health.start_sync()
    if sync is not None:
        sync.join(settings.google.sync_wait)
    filename = _render(main_db, timeseries_db, *_size(width, height))
    return {
        "status": 0,
        "image_url": str(request.url_for("trmnl_image", filename=filename)),
        "filename": filename,
        "refresh_rate": settings.trmnl.refresh_rate,
        "reset_firmware": False,
        "update_firmware": False,
    }


@router.post("/api/log")
async def device_log(request: Request) -> dict:
    """Errors reported by the device."""
    body = await request.body()
    logger.warning("TRMNL device log: %s", body.decode(errors="replace")[:2000])
    return {"status": 200}


@router.get("/trmnl/preview.png")
def preview(
    width: int = WIDTH,
    height: int = HEIGHT,
    main_db: Session = Depends(get_db),
    timeseries_db: Session = Depends(get_timeseries_db),
) -> Response:
    """The current screen, for viewing in a browser."""
    data = gather(main_db, timeseries_db, notice=google_health.status.notice())
    return Response(render(data, *_size(width, height)), media_type="image/png")


@router.get("/trmnl/{filename}.png", name="trmnl_image")
def image(filename: str) -> Response:
    """A screen rendered for /api/display."""
    with _images_lock:
        png = _images.get(filename)
    if png is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Screen no longer available")
    return Response(png, media_type="image/png")
