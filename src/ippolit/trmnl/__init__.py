# TRMNL X screen, served by the ippolit API (the device uses ippolit as its server)

from .routes import router
from .screen import gather, render

__all__ = ["router", "gather", "render"]
