import sqlite3
import pandas as pd

from pathlib import Path

from database import get_connection


# =====================================================
# ETF REPOSITORY
# =====================================================

class ETFRepository:

    def __init__(self):
        self.conn = get_connection()

    # -------------------------------------------------
    # INSERT / UPDATE ETF
    # -------------------------------------------------

    def upsert_etf(self, etf: dict):

        required = ["isin", "fund_name"]

        for field in required:
            if not etf.get(field):
                raise ValueError(
                    f"Campo obbligatorio mancante: {field}"
                )

        query = """
        INSERT INTO etf_master (
            isin,
            fund_name,
            issuer,
            asset_class,
            sub_asset_class,
            benchmark_index,
            replication_method,
            distribution_policy,
            fund_currency,
            domicile,
            inception_date,
            ucits
        )

        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

        ON CONFLICT(isin)
        DO UPDATE SET

            fund_name = COALESCE(excluded.fund_name, etf_master.fund_name),
            issuer = COALESCE(excluded.issuer, etf_master.issuer),
            asset_class = COALESCE(excluded.asset_class, etf_master.asset_class),
            sub_asset_class = COALESCE(excluded.sub_asset_class, etf_master.sub_asset_class),
            benchmark_index = COALESCE(excluded.benchmark_index, etf_master.benchmark_index),
            replication_method = COALESCE(excluded.replication_method, etf_master.replication_method),
            distribution_policy = COALESCE(excluded.distribution_policy, etf_master.distribution_policy),
            fund_currency = COALESCE(excluded.fund_currency, etf_master.fund_currency),
            domicile = COALESCE(excluded.domicile, etf_master.domicile),
            inception_date = COALESCE(excluded.inception_date, etf_master.inception_date),
            ucits = COALESCE(excluded.ucits, etf_master.ucits),
            updated_at = CURRENT_TIMESTAMP
        """

        values = (
            etf.get("isin"),
            etf.get("fund_name"),
            etf.get("issuer"),
            etf.get("asset_class"),
            etf.get("sub_asset_class"),
            etf.get("benchmark_index"),
            etf.get("replication_method"),
            etf.get("distribution_policy"),
            etf.get("fund_currency"),
            etf.get("domicile"),
            etf.get("inception_date"),
            etf.get("ucits")
        )

        self.conn.execute(query, values)

    # -------------------------------------------------
    # INSERT / UPDATE LISTING
    # -------------------------------------------------

    def upsert_listing(self, listing: dict):

        query = """
        INSERT INTO etf_listings (
            isin,
            ticker,
            exchange,
            trading_currency,
            yahoo_ticker,
            active
        )

        VALUES (?, ?, ?, ?, ?, ?)

        ON CONFLICT(
            isin,
            ticker,
            exchange,
            trading_currency
        )

        DO UPDATE SET

            yahoo_ticker = COALESCE(

                excluded.yahoo_ticker,

                etf_listings.yahoo_ticker

            ),

            active = COALESCE(

                excluded.active,

                etf_listings.active

            )
        """

        values = (
            listing.get("isin"),
            listing.get("ticker"),
            listing.get("exchange"),
            listing.get("trading_currency"),
            listing.get("yahoo_ticker"),
            listing.get("active", 1)
        )

        self.conn.execute(query, values)


    # -------------------------------------------------
    # GET ETF
    # -------------------------------------------------

    def get_etf(self, isin: str):

        query = """
        SELECT *
        FROM etf_master
        WHERE isin = ?
        """

        return pd.read_sql_query(
            query,
            self.conn,
            params=(isin,)
        )

    # -------------------------------------------------
    # GET ALL ETFs
    # -------------------------------------------------

    def get_all_etfs(self):

        query = """
        SELECT *
        FROM etf_master
        ORDER BY fund_name
        """

        return pd.read_sql_query(
            query,
            self.conn
        )

    # -------------------------------------------------
    # GET LISTINGS
    # -------------------------------------------------

    def get_listings(self):

        query = """
        SELECT
            l.listing_id,
            l.isin,
            m.fund_name,
            l.ticker,
            l.exchange,
            l.trading_currency,
            l.yahoo_ticker,
            l.active

        FROM etf_listings l

        JOIN etf_master m
            ON l.isin = m.isin

        ORDER BY m.fund_name
        """

        return pd.read_sql_query(
            query,
            self.conn
        )

    # -------------------------------------------------
    # CLOSE CONNECTION
    # -------------------------------------------------

    def close(self):

        self.conn.close()