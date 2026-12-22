CREATE TABLE brokers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(name)) > 0)
);

CREATE TABLE pricing_plans (
    id INTEGER PRIMARY KEY,
    broker_id INTEGER NOT NULL REFERENCES brokers(id),
    name TEXT NOT NULL COLLATE NOCASE CHECK (length(trim(name)) > 0),
    UNIQUE (broker_id, name)
);

CREATE TABLE plan_versions (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES pricing_plans(id),
    status TEXT NOT NULL CHECK (status IN ('verified', 'simulation')),
    valid_from TEXT NOT NULL,
    valid_until TEXT CHECK (valid_until IS NULL OR valid_until > valid_from),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    source_checked_on TEXT,
    CHECK (status <> 'verified' OR source_checked_on IS NOT NULL),
    UNIQUE (plan_id, status, valid_from)
);

CREATE TABLE order_cost_rules (
    plan_version_id INTEGER NOT NULL REFERENCES plan_versions(id),
    order_type TEXT NOT NULL CHECK (order_type IN ('BUY', 'SELL')),
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    fixed_fee TEXT NOT NULL,
    percentage_rate TEXT NOT NULL,
    minimum_fee TEXT,
    maximum_fee TEXT,
    PRIMARY KEY (plan_version_id, order_type, currency)
);
