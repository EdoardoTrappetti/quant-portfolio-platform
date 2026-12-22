PRAGMA foreign_keys = ON;

-- =====================================================
-- 1. ETF MASTER
-- =====================================================

CREATE TABLE IF NOT EXISTS etf_master (

    isin TEXT PRIMARY KEY,

    fund_name TEXT NOT NULL,

    issuer TEXT,

    asset_class TEXT,

    sub_asset_class TEXT,

    benchmark_index TEXT,

    replication_method TEXT,

    distribution_policy TEXT,

    fund_currency TEXT,

    domicile TEXT,

    inception_date TEXT,

    ucits INTEGER CHECK (ucits IN (0, 1)),

    created_at TEXT DEFAULT CURRENT_TIMESTAMP,

    updated_at TEXT DEFAULT CURRENT_TIMESTAMP

);


-- =====================================================
-- 2. ETF LISTINGS
-- =====================================================

CREATE TABLE IF NOT EXISTS etf_listings (

    listing_id INTEGER PRIMARY KEY AUTOINCREMENT,

    isin TEXT NOT NULL,

    ticker TEXT NOT NULL,

    exchange TEXT NOT NULL,

    trading_currency TEXT NOT NULL,

    yahoo_ticker TEXT,

    active INTEGER DEFAULT 1
        CHECK (active IN (0, 1)),

    FOREIGN KEY (isin)
        REFERENCES etf_master(isin),

    UNIQUE (isin, ticker, exchange, trading_currency)

);


-- =====================================================
-- 3. ETF DOCUMENTS
-- =====================================================

CREATE TABLE IF NOT EXISTS etf_documents (

    document_id INTEGER PRIMARY KEY AUTOINCREMENT,

    isin TEXT NOT NULL,

    document_type TEXT NOT NULL,

    language TEXT,

    document_date TEXT,

    source_url TEXT,

    local_path TEXT,

    downloaded_at TEXT DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (isin)
        REFERENCES etf_master(isin)

);


-- =====================================================
-- 4. ETF COSTS
-- =====================================================

CREATE TABLE IF NOT EXISTS etf_costs (

    cost_id INTEGER PRIMARY KEY AUTOINCREMENT,

    isin TEXT NOT NULL,

    cost_type TEXT NOT NULL,

    cost_value REAL NOT NULL,

    valid_from TEXT,

    source TEXT,

    FOREIGN KEY (isin)
        REFERENCES etf_master(isin)

);


-- =====================================================
-- 5. ETF PRICES
-- =====================================================

CREATE TABLE IF NOT EXISTS etf_prices (

    listing_id INTEGER NOT NULL,

    price_date TEXT NOT NULL,

    close_price REAL NOT NULL,

    adjusted_close REAL,

    volume REAL,

    data_source TEXT,

    PRIMARY KEY (listing_id, price_date),

    FOREIGN KEY (listing_id)
        REFERENCES etf_listings(listing_id)

);


-- =====================================================
-- INDEXES
-- =====================================================

CREATE INDEX IF NOT EXISTS idx_listings_isin
ON etf_listings(isin);

CREATE INDEX IF NOT EXISTS idx_documents_isin
ON etf_documents(isin);

CREATE INDEX IF NOT EXISTS idx_costs_isin
ON etf_costs(isin);

CREATE INDEX IF NOT EXISTS idx_prices_date
ON etf_prices(price_date);