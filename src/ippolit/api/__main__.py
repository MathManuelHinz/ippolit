"""Main entry point for the Ippolit API server."""

import sys
import uvicorn

from ..config import settings
from ..logsetup import uvicorn_log_config
from .app import app


def main() -> None:
    """Main entry point for running the API server."""
    try:
        uvicorn.run(
            "ippolit.api.app:app",
            host=settings.api.host,
            port=settings.api.port,
            reload=settings.api.debug,
            log_level="info",
            log_config=uvicorn_log_config(),
        )
    except KeyboardInterrupt:
        print("\nServer stopped by user")
    except Exception as e:
        print(f"Failed to start server: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()