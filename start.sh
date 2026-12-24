#!/bin/sh

python -m ippolit.api &
API_PID=$!

# AirGradient collector; restarted if it ever crashes. On a stop signal it is
# passed on, so the collector can write its last points before exiting.
(
    trap 'kill -TERM "$COLLECTOR_PID" 2>/dev/null; wait "$COLLECTOR_PID"; exit 0' TERM INT
    while true; do
        python -m ippolit.collectors.airgradient &
        COLLECTOR_PID=$!
        wait "$COLLECTOR_PID"
        sleep 10 & wait $!
    done
) &
LOOP_PID=$!

# Website: like `shiny run --host 0.0.0.0 --port 8050 shiny_app.py`, with journal-friendly logging
python -m ippolit.web &
SHINY_PID=$!

# As PID 1 of the container, this script has to forward `podman stop` itself
trap 'kill -TERM "$API_PID" "$LOOP_PID" "$SHINY_PID" 2>/dev/null' TERM INT

# Run until Shiny exits or a stop signal arrives, then stop everything cleanly
wait "$SHINY_PID"
kill -TERM "$API_PID" "$LOOP_PID" "$SHINY_PID" 2>/dev/null
wait
