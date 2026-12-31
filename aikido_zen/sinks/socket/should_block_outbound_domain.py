from aikido_zen.context import get_current_context
from aikido_zen.helpers.is_protection_forced_off_cached import (
    is_protection_forced_off_cached,
)
from aikido_zen.sinks.socket.normalize_hostname import normalize_hostname
from aikido_zen.thread.thread_cache import get_cache


def should_block_outbound_domain(hostname, port):
    process_cache = get_cache()
    if not process_cache:
        return False

    normalized = hostname
    if hostname:
        normalized = normalize_hostname(hostname.lower().rstrip("."))

    # We store the hostname before checking the blocking status
    # This is because if we are in lockdown mode and blocking all new hostnames, it should still
    # show up in the dashboard. This allows the user to allow traffic to newly detected hostnames.
    process_cache.hostnames.add(normalized, port)

    context = get_current_context()
    if is_protection_forced_off_cached(context):
        return False
    if context and process_cache.is_bypassed_ip(context.remote_address):
        return False

    # Rules can be saved with capitals or a trailing dot, so try the exact name first
    config = process_cache.config
    if hostname in config.outbound_domains:
        return config.should_block_outgoing_request(hostname)
    return config.should_block_outgoing_request(normalized)
