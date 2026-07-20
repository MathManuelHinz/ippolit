#!/bin/sh
set -e

python -m ippolit.api &
shiny run --host 0.0.0.0 --port 8050 shiny_app.py
