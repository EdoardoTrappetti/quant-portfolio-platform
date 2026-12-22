import json
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from src.etf.database import SCHEMA_PATH
from src.etf.etf_cost_engine import ETFCostEngine
from src.etf.etf_kid_collector import collect_kid_costs
from src.etf.etf_kid_parser import KIDCosts, KIDParseError, parse_kid_text
from src.etf.etf_kid_provider import FEED, ROOT, ISharesKIDProvider

ISIN = "IE00B4L5Y983"
URL = f"https://www.ishares.com/literature/kiid/eu-priips-test-{ISIN.lower()}-it.pdf"
HEADER = f"""Documento contenente le informazioni chiave
Prodotto: ISIN: {ISIN}
Il presente documento è datato 03
settembre 2026.
"""
MANAGEMENT = "Commissioni di gestione e    0,20% del valore del vostro investimento all’anno."
TRANSACTIONS = "Costi di transazione    -0,01% del valore del vostro investimento all'anno."


class KIDTests(unittest.TestCase):
    def test_parse_distinct_cost_rows(self):
        data = parse_kid_text([HEADER, MANAGEMENT + "\n" + TRANSACTIONS], ISIN)
        self.assertEqual(data, KIDCosts("2026-09-03", Decimal("0.20"), Decimal("-0.01")))

    def test_do_not_guess_ambiguous_or_missing_values(self):
        with self.assertRaisesRegex(KIDParseError, "ISIN"):
            parse_kid_text([HEADER, MANAGEMENT], "IE00B5BMR087")
        with self.assertRaisesRegex(KIDParseError, "ambiguous"):
            parse_kid_text([HEADER, MANAGEMENT + "\n" + MANAGEMENT], ISIN)
        self.assertIsNone(parse_kid_text([HEADER, MANAGEMENT], ISIN).transaction_percent)

    def test_discovery_for_an_isin_without_a_catalog_row(self):
        path = ROOT + "/prodotti/123/test"
        product = "https://www.ishares.com" + path
        ajax = product + "/literature.ajax"

        def download(url, *, params):
            if url == FEED:
                return url, json.dumps({"123": {"isin": ISIN, "productPageUrl": path}}).encode()
            if url == product:
                return url, b'var productLiteratureUrl = "test/literature.ajax"'
            if url == ajax:
                self.assertEqual(params["action"], "ajax")
                return url, f'<a href="{URL}">KID</a>'.encode()
            self.assertEqual(url, URL)
            return url, b"%PDF-fixture"

        provider = ISharesKIDProvider(download)
        products = provider.load_products()
        self.assertEqual(provider.download_kid(ISIN, products[ISIN]), (URL, b"%PDF-fixture"))

    def test_idempotent_persistence_and_unsupported_issuer(self):
        class Provider:
            def load_products(self):
                return {ISIN: {"/product"}}

            def download_kid(self, isin, paths):
                return URL, b"%PDF-fixture"

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executemany(
            "INSERT INTO etf_master (isin, fund_name, issuer) VALUES (?, ?, ?)",
            [(ISIN, "ETF", "iShares"), ("IE00B5BMR087", "Other", "Other issuer")],
        )
        conn.commit()
        with tempfile.TemporaryDirectory() as tmp, patch(
            "src.etf.etf_kid_collector.parse_kid_pdf",
            return_value=KIDCosts("2026-09-03", Decimal("0.20"), Decimal("0.01")),
        ):
            for _ in range(2):
                rows = collect_kid_costs(conn, tmp, as_of="2026-11-17", provider=Provider())
            self.assertEqual([row.status for row in rows], ["verified", "unverified"])
            self.assertEqual(Path(rows[0].pdf_path).read_bytes(), b"%PDF-fixture")
        self.assertEqual(conn.execute("SELECT count(*) FROM etf_documents").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT count(*) FROM etf_costs").fetchone()[0], 2)
        holding = ETFCostEngine(conn).estimate_holding(
            ISIN, 1000, currency="EUR", as_of="2026-09-03",
        )
        self.assertEqual(holding.cost, Decimal("2"))
        self.assertEqual(holding.ter.cost_type, "KID_ONGOING")
