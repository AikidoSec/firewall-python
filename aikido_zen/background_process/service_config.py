"""
Exports ServiceConfig class
"""

from aikido_zen.helpers.ip_matcher import IPMatcher
from aikido_zen.helpers.match_endpoints import match_endpoints


def to_punycode(hostname):
    return ".".join(
        label if label.isascii() else "xn--" + label.encode("punycode").decode()
        for label in hostname.split(".")
    )


# noinspection PyAttributeOutsideInit
class ServiceConfig:
    """Class holding the config of the connection_manager"""

    def __init__(
        self,
        endpoints,
        last_updated_at: int,
        blocked_uids,
        bypassed_ips,
        received_any_stats: bool,
    ):
        # Init the class using update function :
        self.update(
            endpoints, last_updated_at, blocked_uids, bypassed_ips, received_any_stats
        )
        self.revision = 0
        self.block_new_outgoing_requests = False
        self.outbound_domains = {}
        self.excluded_user_ids_from_rate_limiting = set()
        self.request_count_exclusions_exact = set()
        self.request_count_exclusions_suffix = ()
        self.enabled_features = set()

    def update(
        self,
        endpoints,
        last_updated_at: int,
        blocked_uids,
        bypassed_ips,
        received_any_stats: bool,
    ):
        self.last_updated_at = last_updated_at
        self.received_any_stats = bool(received_any_stats)
        self.blocked_uids = set(blocked_uids)
        self.set_endpoints(endpoints)
        self.set_bypassed_ips(bypassed_ips)

    def set_endpoints(self, endpoints):
        """Sets non-graphql endpoints"""

        self._endpoint_data = [
            endpoint for endpoint in endpoints if not endpoint.get("graphql")
        ]
        self.endpoints = [dict(endpoint) for endpoint in self._endpoint_data]

        # Create an IPMatcher instance for each endpoint
        for endpoint in self.endpoints:
            if not "allowedIPAddresses" in endpoint:
                #  This feature is not supported by the current aikido server version
                continue
            if (
                not isinstance(endpoint["allowedIPAddresses"], list)
                or len(endpoint["allowedIPAddresses"]) == 0
            ):
                #  Skip empty allowlist
                continue

            allowed_ips = IPMatcher(endpoint["allowedIPAddresses"])
            if not allowed_ips.is_built():
                # An allowlist that failed to build would block the visitors it should allow.
                continue
            endpoint["allowedIPAddresses"] = allowed_ips

    def to_dict(self):
        return {
            "endpoints": self._endpoint_data,
            "last_updated_at": self.last_updated_at,
            "blocked_uids": list(self.blocked_uids),
            "bypassed_ips": self._bypassed_ip_data,
            "received_any_stats": self.received_any_stats,
            "revision": self.revision,
            "block_new_outgoing_requests": self.block_new_outgoing_requests,
            "outbound_domains": self.outbound_domains,
            "excluded_user_ids_from_rate_limiting": list(
                self.excluded_user_ids_from_rate_limiting
            ),
            "request_count_exclusions_exact": list(self.request_count_exclusions_exact),
            "request_count_exclusions_suffix": list(
                self.request_count_exclusions_suffix
            ),
            "enabled_features": list(self.enabled_features),
        }

    @classmethod
    def from_dict(cls, data):
        config = cls(
            endpoints=data["endpoints"],
            last_updated_at=data["last_updated_at"],
            blocked_uids=data["blocked_uids"],
            bypassed_ips=data["bypassed_ips"],
            received_any_stats=data["received_any_stats"],
        )
        config.revision = data["revision"]
        config.set_block_new_outgoing_requests(data["block_new_outgoing_requests"])
        config.outbound_domains = data["outbound_domains"]
        config.update_excluded_user_ids_from_rate_limiting(
            data["excluded_user_ids_from_rate_limiting"]
        )
        config.request_count_exclusions_exact = set(
            data.get("request_count_exclusions_exact", [])
        )
        config.request_count_exclusions_suffix = tuple(
            data.get("request_count_exclusions_suffix", [])
        )
        config.update_enabled_features(data["enabled_features"])
        return config

    def get_endpoints(self, route_metadata):
        """
        Gets the endpoint that matches the current context
        route_metadata object includes route, url and method
        """
        return match_endpoints(route_metadata, self.endpoints)

    def set_bypassed_ips(self, bypassed_ips):
        """Creates an IPMatcher from the given bypassed ip set"""
        self._bypassed_ip_data = list(bypassed_ips)
        self.bypassed_ips = IPMatcher(self._bypassed_ip_data)

    def is_bypassed_ip(self, ip):
        """Checks if the IP is on the bypass list"""
        return self.bypassed_ips.has(ip)

    def update_excluded_user_ids_from_rate_limiting(self, user_ids):
        """Replaces the set of user IDs excluded from rate limiting"""
        self.excluded_user_ids_from_rate_limiting = set(user_ids)

    def is_user_excluded_from_rate_limiting(self, user_id):
        """Checks if the user ID is excluded from rate limiting"""
        return str(user_id) in self.excluded_user_ids_from_rate_limiting

    def update_request_count_exclusions(self, exclusions):
        """Replaces the routes that aren't counted in the total request count"""
        exact = exclusions.get("exact")
        suffix = exclusions.get("suffix")
        self.request_count_exclusions_exact = (
            set(exact) if isinstance(exact, list) else set()
        )
        if not isinstance(suffix, list):
            suffix = []
        # An empty suffix would match every route.
        self.request_count_exclusions_suffix = tuple(
            s for s in suffix if isinstance(s, str) and s
        )

    def is_excluded_from_request_count(self, route):
        """Checks if the route isn't counted in the total request count"""
        return route in self.request_count_exclusions_exact or route.endswith(
            self.request_count_exclusions_suffix
        )

    def update_enabled_features(self, features):
        """Sets the server-provided feature flags"""
        self.enabled_features = set(features)

    def is_feature_enabled(self, feature) -> bool:
        """Checks if `feature` is enabled via server-provided config"""
        return feature in self.enabled_features

    def update_outbound_domains(self, domains):
        rules = {domain["hostname"]: domain["mode"] for domain in domains}
        # HTTP clients connect to the punycode spelling of names with special letters
        for hostname in [name for name in rules if not name.isascii()]:
            rules[to_punycode(hostname)] = rules[hostname]
        self.outbound_domains = rules

    def set_block_new_outgoing_requests(self, value: bool):
        """Set whether to block new outgoing requests"""
        self.block_new_outgoing_requests = bool(value)

    def should_block_outgoing_request(self, hostname: str) -> bool:
        if not self.outbound_domains:
            return self.block_new_outgoing_requests

        mode = self.outbound_domains.get(hostname)
        # Most specific wildcard first. Stops before "*.com", which isn't a valid rule.
        while mode is None and hostname and hostname.count(".") > 1:
            hostname = hostname.partition(".")[2]
            mode = self.outbound_domains.get("*." + hostname)

        if self.block_new_outgoing_requests:
            # Only allow outgoing requests if the mode is "allow"
            # mode is None for unknown hostnames, so they get blocked
            return mode != "allow"

        # Only block outgoing requests if the mode is "block"
        return mode == "block"
