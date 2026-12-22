CREATE TABLE order_cost_rules_v2 (
    plan_version_id INTEGER NOT NULL REFERENCES plan_versions(id),
    order_type TEXT NOT NULL CHECK (order_type IN ('BUY', 'SELL', 'PAC_INITIAL', 'PAC_RECURRING', 'PAC_SELL')),
    currency TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    fixed_fee TEXT NOT NULL,
    percentage_rate TEXT NOT NULL,
    minimum_fee TEXT,
    maximum_fee TEXT,
    PRIMARY KEY (plan_version_id, order_type, currency)
);

INSERT INTO order_cost_rules_v2 (
    plan_version_id, order_type, currency, fixed_fee, percentage_rate, minimum_fee, maximum_fee
)
SELECT plan_version_id, order_type, currency, fixed_fee, percentage_rate, minimum_fee, maximum_fee
FROM order_cost_rules;

DROP TABLE order_cost_rules;
ALTER TABLE order_cost_rules_v2 RENAME TO order_cost_rules;
