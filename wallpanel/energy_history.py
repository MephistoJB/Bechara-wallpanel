"""Read only today’s allowlisted HA recorder statistics on the existing connection."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HOUR = 3_600_000


@dataclass(frozen=True)
class Energy:
    mode: str
    sources: dict[str, tuple[str, int]]
    zone: ZoneInfo

    def midnight(self, end):
        local = datetime.fromtimestamp(end / 1000, self.zone)
        return local.replace(hour=0, minute=0, second=0, microsecond=0, fold=0)

    def query(self, end, states):
        ids = sorted({entity for entity, _ in self.sources.values()} & states.keys())
        start = self.midnight(end)
        plot = self.mode == "plot"
        if not ids or plot and end < int(start.timestamp() * 1000) + HOUR:
            return None
        return {
            "type": "recorder/statistics_during_period",
            "statistic_ids": ids,
            "period": "hour" if plot else "day",
            "types": ["mean" if plot else "change"],
            "start_time": start.isoformat(),
            "end_time": datetime.fromtimestamp(end / 1000, self.zone).isoformat(),
        }

    def project(self, result, end):
        midnight = self.midnight(end)
        start = int(midnight.timestamp() * 1000)
        tomorrow = int((midnight + timedelta(days=1)).timestamp() * 1000)
        day = self.mode == "day"
        count = 1 if day else (end - start) // HOUR
        output = {}
        for key, (entity, factor) in self.sources.items():
            samples = [None] * count
            rows = result.get(entity)
            if isinstance(rows, list) and len(rows) <= 26:
                seen = set()
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    at = row.get("start")
                    if type(at) is not int or (at - start) % HOUR:
                        continue
                    index = (at - start) // HOUR
                    if not 0 <= index < count:
                        continue
                    expected = tomorrow if day else at + HOUR
                    if row.get("end") != expected:
                        continue
                    n = row.get("change" if day else "mean")
                    if (
                        index in seen
                        or type(n) not in (int, float)
                        or not -1e15 < n < 1e15
                        or (day and n < 0)
                    ):
                        samples[index] = None
                    else:
                        samples[index] = round(n * factor, 6)
                    seen.add(index)
            output[key] = samples[0] if day else samples
        return {"end": end, self.mode: output}
