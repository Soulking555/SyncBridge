"""Updates the database tables, then starts the service: python -m payment_service"""

import sys

import uvicorn
from syncbridge_common.postgres import upgrade
from syncbridge_common.settings import ConfigurationError, load_settings

from payment_service.main import build_app
from payment_service.settings import PaymentSettings

if __name__ == "__main__":
    try:
        settings = load_settings(PaymentSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    app = build_app(settings)
    upgrade("payment_service", settings.database_url.get_secret_value())
    # Without its own log settings, Uvicorn uses the JSON logs. Requests are already logged.
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
