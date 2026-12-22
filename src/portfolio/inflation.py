"""Load the Italian all-items HICP from its first full Eurostat release."""

from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite

import requests

DATASET = "prc_hicp_fpd"
URL = f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{DATASET}"
SERIES = {"freq": "M", "geo": "IT", "unit": "RCH_A", "coicop18": "TOTAL", "release": "FIN"}


@dataclass(frozen=True)
class InflationAssumption:
    annual_percent: float
    source: str
    reference_month: str | None = None
    dataset: str | None = None


def load_italian_hicp(as_of):
    """Allow the full publication month to elapse before using an observation."""
    valuation_day = date.fromisoformat(as_of)
    previous_month_end = valuation_day.replace(day=1) - timedelta(days=1)
    reference_month = (previous_month_end.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    try:
        response = requests.get(URL, params={**SERIES, "time": reference_month}, timeout=(5, 15))
        response.raise_for_status()
        payload = response.json()
        dimensions = {**SERIES, "time": reference_month}
        if (set(payload["id"]) != set(dimensions)
                or payload["size"] != [1] * len(dimensions)
                or any(payload["dimension"][key]["category"]["index"] != {value: 0}
                       for key, value in dimensions.items())):
            raise ValueError("Unexpected Eurostat series or observation month")
        values = payload["value"]
        percent = float(values["0"] if isinstance(values, dict) else values[0])
        if not isfinite(percent) or percent <= -100:
            raise ValueError("Invalid annual HICP rate")
    except (requests.RequestException, IndexError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            f"Italian HICP unavailable for {reference_month} ({exc}). "
            "Retry or supply --inflation for an explicit scenario."
        ) from exc
    return InflationAssumption(percent, response.url, reference_month, DATASET)
