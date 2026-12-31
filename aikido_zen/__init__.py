"""
Aggregates from the different modules
"""

# pylint: disable=wrong-import-position
import sys

_zen_lazy_imports_filter = None


def _keep_zen_imports_eager():
    """
    Python 3.15 can make every import lazy (PYTHON_LAZY_IMPORTS=all), and Zen then
    stops protecting requests after the first one. Keep Zen's own imports eager;
    all other imports still follow the app's lazy imports filter.
    """
    global _zen_lazy_imports_filter  # pylint: disable=global-statement
    if not hasattr(sys, "set_lazy_imports_filter"):
        return
    app_filter = sys.get_lazy_imports_filter()  # pylint: disable=no-member
    if app_filter is not None and app_filter is _zen_lazy_imports_filter:
        return

    def lazy_imports_filter(importer, name, fromlist):
        if importer and importer.startswith("aikido_zen"):
            return False
        return app_filter is None or app_filter(importer, name, fromlist)

    _zen_lazy_imports_filter = lazy_imports_filter
    sys.set_lazy_imports_filter(lazy_imports_filter)  # pylint: disable=no-member


# Runs before the imports below, so that they are already eager.
_keep_zen_imports_eager()

import os

# Re-export functions :
from aikido_zen.context.users import set_user
from aikido_zen.context.track import track
from aikido_zen.helpers.ai_network_capture import is_ai_network_capture_enabled
from aikido_zen.helpers.check_gevent import check_gevent
from aikido_zen.helpers.gil_not_enabled import gil_not_enabled
from aikido_zen.helpers.python_version_not_supported import python_version_not_supported
from aikido_zen.middleware import should_block_request
from aikido_zen.middleware.set_rate_limit_group import set_rate_limit_group

# Import logger
from aikido_zen.helpers.logging import logger

# Import background process
from aikido_zen.background_process import check_socket_access, start_background_process

# Load environment variables and constants
from aikido_zen.config import PKG_VERSION
from aikido_zen.helpers.aikido_disabled_flag_active import aikido_disabled_flag_active


def protect(mode="daemon", token=""):
    """
    Mode can be set to :
    - daemon : Default, imports sinks/sources and starts background_process
    - daemon_only: Only starts background process and doesn't wrap
    - daemon_disabled : This will import sinks/sources but won't start a background process
    Protect user's application
    """
    if aikido_disabled_flag_active():
        # Do not run any aikido code when the disabled flag is on
        return
    if python_version_not_supported():
        return
    if gil_not_enabled():
        return
    if not check_socket_access():
        return  # Unable to start background process
    if check_gevent():
        return  # gevent is not compatible with zen.

    # The app can have replaced Zen's lazy imports filter since aikido_zen was imported.
    _keep_zen_imports_eager()

    if token:
        os.environ["AIKIDO_TOKEN"] = token

    if mode in ("daemon", "daemon_only"):
        start_background_process()
    if mode == "daemon_only":
        # Do not import sinks/sources
        return
    if mode == "daemon_disabled":
        logger.debug("Not starting the background process, daemon disabled.")

    # pylint: disable=unused-import
    import aikido_zen.sinks.builtins_import

    # Import sources
    import aikido_zen.sources.django
    import aikido_zen.sources.flask
    import aikido_zen.sources.quart
    import aikido_zen.sources.starlette
    import aikido_zen.sources.fastapi
    import aikido_zen.sources.odoo
    import aikido_zen.sources.xml_sources.xml
    import aikido_zen.sources.xml_sources.lxml

    # Import DB Sinks
    import aikido_zen.sinks.pymysql
    import aikido_zen.sinks.mysqlclient
    import aikido_zen.sinks.pymongo
    import aikido_zen.sinks.psycopg2
    import aikido_zen.sinks.psycopg
    import aikido_zen.sinks.asyncpg
    import aikido_zen.sinks.clickhouse_driver
    import aikido_zen.sinks.sqlite3

    import aikido_zen.sinks.builtins
    import aikido_zen.sinks.os
    import aikido_zen.sinks.pathlib
    import aikido_zen.sinks.shutil
    import aikido_zen.sinks.io
    import aikido_zen.sinks.http_client
    import aikido_zen.sinks.socket

    # Import shell sinks
    import aikido_zen.sinks.os_system
    import aikido_zen.sinks.subprocess

    # Import AI sinks
    if not is_ai_network_capture_enabled():
        import aikido_zen.sinks.openai
        import aikido_zen.sinks.anthropic
        import aikido_zen.sinks.mistralai
    import aikido_zen.sinks.botocore

    # Import HTTP client sinks
    import aikido_zen.sinks.httpx
    import aikido_zen.sinks.httpx2
    import aikido_zen.sinks.requests
    import aikido_zen.sinks.urllib3

    logger.info("Zen by Aikido v%s starting.", PKG_VERSION)
