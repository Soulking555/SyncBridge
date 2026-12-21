"""Updates the database tables, then starts the Engine API: python -m integration_engine

The worker is a separate program: python -m integration_engine.worker
"""

import sys

import uvicorn
from syncbridge_common.postgres import upgrade
from syncbridge_common.settings import ConfigurationError, load_settings

from integration_engine.main import build_app
from integration_engine.settings import ApiSettings

if __name__ == "__main__":
    try:
        settings = load_settings(ApiSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    app = build_app(settings)
    upgrade("integration_engine", settings.database_url.get_secret_value())
    # Without its own log settings, Uvicorn uses the JSON logs. Requests are already logged.
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
