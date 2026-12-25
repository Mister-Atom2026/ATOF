"""Persistent ambient patrol share, measured in percentage points."""

from constants import NPC_TRAFFIC_PATROL_CHANCE


class TrafficPatrolPolicy:
    MAX_PERCENT = 80
    DEFAULT_PERCENT = round(NPC_TRAFFIC_PATROL_CHANCE * 100)

    def __init__(self, percent=None, day_had_crime=False):
        if isinstance(percent, bool) or not isinstance(percent, int):
            percent = self.DEFAULT_PERCENT
        self.percent = max(0, min(self.MAX_PERCENT, percent))
        self.day_had_crime = day_had_crime is True

    @property
    def chance(self):
        return self.percent / 100

    def record_crime(self):
        self.percent = min(self.MAX_PERCENT, self.percent + 1)
        self.day_had_crime = True

    def advance_days(self, days):
        """Close the current day and any additional full days elapsed."""
        if days <= 0:
            return
        peaceful_days = days - int(self.day_had_crime)
        self.percent = max(0, self.percent - peaceful_days)
        self.day_had_crime = False

    def to_save_data(self):
        return {
            "traffic_patrol_percent": self.percent,
            "traffic_day_had_crime": self.day_had_crime,
        }

    @classmethod
    def from_save_data(cls, data):
        data = data or {}
        return cls(data.get("traffic_patrol_percent"), data.get("traffic_day_had_crime"))
