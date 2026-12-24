"""Runs the Shiny website (shiny_app.py, port 8050) like `shiny run`, but with logging that
the journal reads correctly (see logsetup). Started by start.sh from the repo folder.

`shiny.run_app` builds its logging config from a copy of uvicorn's default, so replacing
that default first is enough; everything else is exactly what `shiny run` does.
"""

import shiny
import uvicorn.config

from .logsetup import uvicorn_log_config


def main() -> None:
    uvicorn.config.LOGGING_CONFIG = uvicorn_log_config()
    shiny.run_app("shiny_app:app", host="0.0.0.0", port=8050)


if __name__ == "__main__":
    main()
