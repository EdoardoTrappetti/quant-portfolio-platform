"""Check the structure and provenance of reviewed annual cost observations."""

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

from ..brokers.broker_database import decimal_amount, iso_date


@dataclass(frozen=True)
class CostObservation:
    product_type: str
    annual_percent: Decimal
    observed_on: str
    source: str


def load_cost_sources(path):
    """Load an editor-reviewed iShares catalog indexed by ISIN and date."""
    observations = defaultdict(dict)
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        expected = ["isin", "product_type", "annual_percent", "observed_on", "source"]
        if reader.fieldnames != expected:
            raise ValueError(f"{path}: expected columns {', '.join(expected)}")
        for row in reader:
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("wrong number of fields")
                isin = row["isin"]
                if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
                    raise ValueError("invalid ISIN format")
                kind = row["product_type"]
                if kind not in ("ETF", "ETC"):
                    raise ValueError("product_type must be ETF or ETC")
                annual_percent = decimal_amount(row["annual_percent"], "annual_percent")
                if annual_percent > 100:
                    raise ValueError("annual_percent exceeds 100")
                observed_on = iso_date(row["observed_on"])
                source = row["source"]
                url = urlsplit(source)
                if (url.scheme != "https" or url.netloc.lower() not in ("ishares.com", "www.ishares.com")
                        or "/literature/fact-sheet/" not in url.path or not url.path.endswith(".pdf")):
                    raise ValueError("expected an official iShares factsheet URL")
                observation = CostObservation(kind, annual_percent, observed_on, source)
                previous = observations[isin].setdefault(observed_on, observation)
                if previous != observation:
                    raise ValueError(f"conflicting observations for {isin} on {observed_on}")
            except ValueError as exc:
                raise ValueError(f"{path}:{reader.line_num}: {exc}") from exc
    return observations
