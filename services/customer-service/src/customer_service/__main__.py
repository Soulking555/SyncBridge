"""Starts the service: python -m customer_service"""

import sys

import uvicorn
from syncbridge_common.settings import ConfigurationError, load_settings

from customer_service.main import build_app
from customer_service.settings import CustomerSettings

if __name__ == "__main__":
    try:
        settings = load_settings(CustomerSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    # Without its own log settings, Uvicorn uses the JSON logs. Requests are already logged.
    uvicorn.run(
        build_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
    )
