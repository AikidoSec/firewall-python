import aikido_zen.helpers.get_current_unixtime_ms as t
from aikido_zen.storage.statistics.operations import Operations


class Statistics:
    """
    Stores: hits, counts of attacks (split up in detected/blocked), count of rate-limited requests,
    statistics for operations (i.e. how many times did we see a query being executed),
    and how many requests matched each IP list and user agent list
    """

    def __init__(self):
        self.total_hits = 0

        self.attacks_detected = 0
        self.attacks_blocked = 0

        self.attack_waves_detected = 0
        self.attack_waves_blocked = 0

        self.rate_limited_hits = 0
        self.started_at = t.get_unixtime_ms()
        self.operations = Operations()
        self.ip_addresses_breakdown = {}
        self.user_agents_breakdown = {}

    def clear(self):
        # Keep the -1 of a decoy whose hit was already synced, so that totals stay exact.
        self.total_hits = min(self.total_hits, 0)

        self.attacks_detected = 0
        self.attacks_blocked = 0

        self.attack_waves_detected = 0
        self.attack_waves_blocked = 0

        self.rate_limited_hits = 0
        self.started_at = t.get_unixtime_ms()
        self.operations.clear()
        self.ip_addresses_breakdown = {}
        self.user_agents_breakdown = {}

    def increment_total_hits(self):
        self.total_hits += 1

    def decrement_total_hits(self):
        self.total_hits -= 1

    def on_detected_attack(self, blocked, operation):
        self.attacks_detected += 1
        if blocked:
            self.attacks_blocked += 1
        self.operations.on_detected_attack(blocked, operation)

    def on_rate_limit(self):
        self.rate_limited_hits += 1

    def on_detected_attack_wave(self, blocked: bool):
        self.attack_waves_detected += 1
        if blocked:
            self.attack_waves_blocked += 1

    def on_ip_address_matches(self, keys):
        count_matches(self.ip_addresses_breakdown, keys)

    def on_user_agent_matches(self, keys):
        count_matches(self.user_agents_breakdown, keys)

    def get_record(self):
        current_time = t.get_unixtime_ms()
        return {
            "startedAt": self.started_at,
            "endedAt": current_time,
            "requests": {
                "total": max(self.total_hits, 0),
                "rateLimited": self.rate_limited_hits,
                "aborted": 0,  # statistic currently not in use
                "attacksDetected": {
                    "total": self.attacks_detected,
                    "blocked": self.attacks_blocked,
                },
                "attackWaves": {
                    "total": self.attack_waves_detected,
                    "blocked": self.attack_waves_blocked,
                },
            },
            "operations": dict(self.operations),
            "userAgents": {"breakdown": dict(self.user_agents_breakdown)},
            "ipAddresses": {"breakdown": dict(self.ip_addresses_breakdown)},
        }

    def import_from_record(self, record):
        attacks_detected = record.get("requests", {}).get("attacksDetected", {})
        attack_waves = record.get("requests", {}).get("attackWaves", {})
        self.total_hits += record.get("requests", {}).get("total", 0)
        self.rate_limited_hits += record.get("requests", {}).get("rateLimited", 0)
        self.attacks_detected += attacks_detected.get("total", 0)
        self.attacks_blocked += attacks_detected.get("blocked", 0)
        self.attack_waves_detected += attack_waves.get("total", 0)
        self.attack_waves_blocked += attack_waves.get("blocked", 0)
        self.operations.update(record.get("operations", {}))

    def empty(self):
        if self.total_hits > 0:
            return False
        if self.attacks_detected > 0:
            return False
        if self.attack_waves_detected > 0:
            return False
        if len(self.operations) > 0:
            return False
        return True


def count_matches(breakdown, keys):
    for key in keys:
        breakdown[key] = breakdown.get(key, 0) + 1
