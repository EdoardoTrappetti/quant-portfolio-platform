"""Download official KIDs, verify their contents and persist the extracted costs."""

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from requests import RequestException

from ..brokers.broker_database import iso_date
from .etf_cost_engine import ETFCostDataError, ETFCostEngine
from .etf_kid_parser import KIDParseError, parse_kid_pdf
from .etf_kid_provider import ISharesKIDProvider, KIDSourceError

ISSUERS = {"ishares", "blackrock"}


@dataclass
class KIDCoverage:
    isin: str
    fund_name: str
    as_of: str
    status: str = "unverified"
    document_date: str = ""
    ongoing_percent: str = ""
    transaction_percent: str = ""
    source: str = ""
    pdf_path: str = ""
    detail: str = ""


def _archive_pdf(directory, row, pdf):
    digest = sha256(pdf).hexdigest()
    destination = directory / f"{row.isin}_{row.document_date}_{digest}.pdf"
    directory.mkdir(parents=True, exist_ok=True)
    if not destination.is_file():
        with NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(pdf)
                stream.close()
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
    return str(destination.resolve())


def _save(connection, row, costs):
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        ETFCostEngine(connection).record_kid_ongoing(
            row.isin, costs.ongoing_percent, valid_from=row.document_date, source=row.source,
        )
        if costs.transaction_percent is not None:
            existing = connection.execute(
                """SELECT cost_value, source FROM etf_costs
                   WHERE isin = ? AND cost_type = 'KID_TRANSACTION' AND valid_from = ?""",
                (row.isin, row.document_date),
            ).fetchall()
            transaction = (float(costs.transaction_percent), row.source)
            if not existing:
                connection.execute(
                    """INSERT INTO etf_costs (isin, cost_type, cost_value, valid_from, source)
                       VALUES (?, 'KID_TRANSACTION', ?, ?, ?)""",
                    (row.isin, transaction[0], row.document_date, row.source),
                )
            elif len(existing) != 1 or tuple(existing[0]) != transaction:
                raise ETFCostDataError("Conflicting KID transaction cost for the same date")
        connection.execute(
            """INSERT INTO etf_documents
                   (isin, document_type, language, document_date, source_url, local_path)
               SELECT ?, 'PRIIPS_KID', 'it', ?, ?, ?
               WHERE NOT EXISTS (
                   SELECT 1 FROM etf_documents WHERE isin = ? AND document_type = 'PRIIPS_KID'
                   AND document_date = ? AND source_url = ? AND local_path = ?
               )""",
            (row.isin, row.document_date, row.source, row.pdf_path,
             row.isin, row.document_date, row.source, row.pdf_path),
        )


def collect_kid_costs(connection, archive, *, as_of, isins=(), provider=None):
    day = iso_date(as_of)
    provider = ISharesKIDProvider() if provider is None else provider
    selected = set(isins)
    funds = [
        (isin, name, issuer) for isin, name, issuer in connection.execute(
            "SELECT isin, fund_name, issuer FROM etf_master ORDER BY isin"
        ) if not selected or isin in selected
    ]
    unknown = selected.difference(isin for isin, _, _ in funds)
    rows = [KIDCoverage(isin, "", day, detail="ISIN absent from etf_master") for isin in sorted(unknown)]
    products = {}
    source_error = ""
    if any((issuer or "").strip().casefold() in ISSUERS for _, _, issuer in funds):
        try:
            products = provider.load_products()
        except (KIDSourceError, RequestException, ValueError) as exc:
            source_error = str(exc)

    def retrieve(fund):
        isin, name, issuer = fund
        row = KIDCoverage(isin, name, day)
        if (issuer or "").strip().casefold() not in ISSUERS:
            row.detail = "No automatic KID source configured for this issuer"
        elif source_error:
            row.detail = source_error
        else:
            try:
                row.source, pdf = provider.download_kid(isin, products.get(isin))
                costs = parse_kid_pdf(pdf, isin)
                row.document_date = costs.document_date
                if costs.document_date > day:
                    row.detail = "Current KID postdates the requested date"
                else:
                    return row, costs, pdf
            except (KIDSourceError, RequestException, KIDParseError) as exc:
                row.detail = str(exc)
        return row, None, None

    # Limit concurrent requests to the issuer and keep all SQLite writes on the
    # main thread. Batches bound the number of downloaded PDFs held in memory.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(funds), 8):
            for row, costs, pdf in pool.map(retrieve, funds[start:start + 8]):
                rows.append(row)
                if costs is None:
                    continue
                row.ongoing_percent = str(costs.ongoing_percent)
                if costs.transaction_percent is not None:
                    row.transaction_percent = str(costs.transaction_percent)
                try:
                    row.pdf_path = _archive_pdf(Path(archive), row, pdf)
                    _save(connection, row, costs)
                except (ETFCostDataError, ValueError) as exc:
                    row.status = "conflict"
                    row.detail = str(exc)
                except (OSError, sqlite3.IntegrityError) as exc:
                    row.detail = str(exc)
                else:
                    row.status = "verified"
                    if costs.transaction_percent is None:
                        row.status = "partial"
                        row.detail = "Annual ongoing charge verified; transaction cost unreadable"
    return rows
