"""Updates the database tables, then starts the service: python -m shipping_service"""

import sys

import uvicorn
from syncbridge_common.postgres import upgrade
from syncbridge_common.settings import ConfigurationError, load_settings

from shipping_service.main import build_app
from shipping_service.settings import ShippingSettings

if __name__ == "__main__":
    try:
        settings = load_settings(ShippingSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    app = build_app(settings)
    upgrade("shipping_service", settings.database_url.get_secret_value())
    # Without its own log settings, Uvicorn uses the JSON logs. Requests are already logged.
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
