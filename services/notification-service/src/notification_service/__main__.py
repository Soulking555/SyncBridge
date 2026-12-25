"""Updates the database tables, then starts the service: python -m notification_service"""

import sys

import uvicorn
from syncbridge_common.postgres import upgrade
from syncbridge_common.settings import ConfigurationError, load_settings

from notification_service.main import build_app
from notification_service.settings import NotificationSettings

if __name__ == "__main__":
    try:
        settings = load_settings(NotificationSettings)
    except ConfigurationError as error:
        sys.exit(str(error))
    app = build_app(settings)
    upgrade("notification_service", settings.database_url.get_secret_value())
    # Without its own log settings, Uvicorn uses the JSON logs. Requests are already logged.
    uvicorn.run(app, host=settings.host, port=settings.port, log_config=None, access_log=False)
