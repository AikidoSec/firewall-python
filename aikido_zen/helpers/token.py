"""
Helper module for token
"""

import os
import re
from aikido_zen.helpers.logging import logger


class Token:
    """Class that encapsulates the token"""

    def __init__(self, token):
        if not isinstance(token, str):
            raise ValueError("Token should be an instance of string")
        if len(token) == 0:
            raise ValueError("Token cannot be an empty string")
        self.token = token

    def __str__(self):
        return self.token


def get_token_from_env():
    """
    Fetches the token from the env variable "AIKIDO_TOKEN"
    """
    aikido_token_env = os.getenv("AIKIDO_TOKEN", "").strip()
    if not aikido_token_env:
        return None
    # Tokens are visible ASCII; a line break inside one would make http.client log it.
    if not re.fullmatch(r"[!-~]+", aikido_token_env):
        logger.warning("AIKIDO_TOKEN contains an invalid character, ignoring it.")
        return None
    return Token(aikido_token_env)


def extract_region_from_token(token):
    """
    Extracts the region from a runtime token.

    New format: AIK_RUNTIME_{sys_group_id}_{service_id}_{region}_{random}
    Old format: AIK_RUNTIME_{sys_group_id}_{service_id}_{random}
    """
    if not token or not token.startswith("AIK_RUNTIME_"):
        return "EU"

    token_without_prefix = token[len("AIK_RUNTIME_") :]
    parts = token_without_prefix.split("_")

    if len(parts) == 4:
        return parts[2]

    return "EU"
