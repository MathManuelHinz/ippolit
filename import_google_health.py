"""
Import Google Health data into the Ippolit database.

Kept for the old command; the import now lives in ippolit.collectors.google_health
(see there for the fields and options), which the TRMNL screen also runs on every
refresh. Same as: python -m ippolit.collectors.google_health [options]
"""

from ippolit.collectors.google_health import main

if __name__ == "__main__":
    main()
