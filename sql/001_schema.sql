CREATE TABLE IF NOT EXISTS trades (
    trade_id BIGSERIAL PRIMARY KEY,
    month INTEGER NOT NULL CHECK (month BETWEEN 190001 AND 299912),
    week_start DATE NOT NULL,
    account TEXT NOT NULL CHECK (account <> ''),
    security TEXT NOT NULL CHECK (security <> ''),
    option_type TEXT NOT NULL CHECK (option_type <> ''),
    action TEXT NOT NULL CHECK (action <> ''),
    qty INTEGER NOT NULL DEFAULT 0,
    strike NUMERIC(14,4) NOT NULL DEFAULT 0,
    expires DATE NOT NULL,
    premium_per_share NUMERIC(14,4) NOT NULL DEFAULT 0,
    premium NUMERIC(14,2) NOT NULL DEFAULT 0,
    block INTEGER NOT NULL DEFAULT 0,
    block_id TEXT NOT NULL DEFAULT 'UNASSIGNED'
);

CREATE TABLE IF NOT EXISTS owned_shares (
    block_id TEXT PRIMARY KEY,
    account TEXT NOT NULL CHECK (account <> ''),
    security TEXT NOT NULL CHECK (security <> ''),
    block INTEGER NOT NULL CHECK (block > 0),
    invested_capital NUMERIC(14,2) NOT NULL DEFAULT 0,
    current_value NUMERIC(14,2) NOT NULL DEFAULT 0,
    total_premium NUMERIC(14,2) NOT NULL DEFAULT 0,
    realized_gains NUMERIC(14,2) NOT NULL DEFAULT 0,
    net_gain NUMERIC(14,2) NOT NULL DEFAULT 0,
    roc NUMERIC(14,8) NOT NULL DEFAULT 0,
    UNIQUE(account, security, block)
);

CREATE TABLE IF NOT EXISTS security_performance (
    security TEXT PRIMARY KEY,
    total_premium NUMERIC(14,2) NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS account_growth (
    account_growth_id BIGSERIAL PRIMARY KEY,
    as_of_date DATE NOT NULL UNIQUE,
    matt_individual NUMERIC(14,2) NOT NULL DEFAULT 0,
    matt_roth NUMERIC(14,2) NOT NULL DEFAULT 0,
    matt_rollover NUMERIC(14,2) NOT NULL DEFAULT 0,
    nikki_roth NUMERIC(14,2) NOT NULL DEFAULT 0,
    nikki_rollover NUMERIC(14,2) NOT NULL DEFAULT 0,
    hsba NUMERIC(14,2) NOT NULL DEFAULT 0,
    hsa NUMERIC(14,2) NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    boy INTEGER NOT NULL DEFAULT 0,
    initial_value NUMERIC(14,2) NOT NULL DEFAULT 0,
    current_adjusted NUMERIC(14,2) NOT NULL DEFAULT 0,
    year_increase NUMERIC(14,2) NOT NULL DEFAULT 0,
    total_increase NUMERIC(14,2) NOT NULL DEFAULT 0,
    percent_increase NUMERIC(12,6) NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS net_worth (
    net_worth_id BIGSERIAL PRIMARY KEY,
    as_of_date DATE NOT NULL UNIQUE,
    investments NUMERIC(14,2) NOT NULL DEFAULT 0,
    inprs NUMERIC(14,2) NOT NULL DEFAULT 0,
    esop NUMERIC(14,2) NOT NULL DEFAULT 0,
    house NUMERIC(14,2) NOT NULL DEFAULT 0,
    cars NUMERIC(14,2) NOT NULL DEFAULT 0,
    bank NUMERIC(14,2) NOT NULL DEFAULT 0,
    loan NUMERIC(14,2) NOT NULL DEFAULT 0,
    mortgage NUMERIC(14,2) NOT NULL DEFAULT 0,
    credit_card NUMERIC(14,2) NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_trades_month ON trades(month);
CREATE INDEX IF NOT EXISTS ix_trades_week_start ON trades(week_start);
CREATE INDEX IF NOT EXISTS ix_trades_account ON trades(account);
CREATE INDEX IF NOT EXISTS ix_trades_security ON trades(security);
CREATE INDEX IF NOT EXISTS ix_trades_action ON trades(action);
CREATE INDEX IF NOT EXISTS ix_trades_option_type ON trades(option_type);
CREATE INDEX IF NOT EXISTS ix_trades_block_id ON trades(block_id);
CREATE INDEX IF NOT EXISTS ix_trades_account_security_block ON trades(account, security, block);
CREATE INDEX IF NOT EXISTS ix_trades_month_account ON trades(month, account);
CREATE INDEX IF NOT EXISTS ix_trades_month_security ON trades(month, security);
CREATE INDEX IF NOT EXISTS ix_owned_shares_account ON owned_shares(account);
CREATE INDEX IF NOT EXISTS ix_owned_shares_security ON owned_shares(security);
CREATE INDEX IF NOT EXISTS ix_account_growth_as_of_date ON account_growth(as_of_date);
CREATE INDEX IF NOT EXISTS ix_net_worth_as_of_date ON net_worth(as_of_date);

CREATE OR REPLACE VIEW v_monthly_premium AS
WITH monthly AS (
    SELECT month, SUM(premium)::NUMERIC(14,2) AS premium
    FROM trades
    GROUP BY month
)
SELECT
    month,
    premium,
    SUM(premium) OVER (ORDER BY month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS total_premium_as_of_month,
    AVG(premium) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS rolling_3_month_avg,
    AVG(premium) OVER (ORDER BY month ROWS BETWEEN 5 PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS rolling_6_month_avg
FROM monthly;

CREATE OR REPLACE VIEW v_weekly_revenue AS
WITH weekly AS (
    SELECT week_start, SUM(premium)::NUMERIC(14,2) AS premium
    FROM trades
    GROUP BY week_start
)
SELECT
    week_start,
    premium,
    AVG(premium) OVER (ORDER BY week_start ROWS BETWEEN 3 PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS rolling_4_week_avg,
    AVG(premium) OVER (ORDER BY week_start ROWS BETWEEN 7 PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS rolling_8_week_avg,
    AVG(premium) OVER (ORDER BY week_start ROWS BETWEEN 12 PRECEDING AND CURRENT ROW)::NUMERIC(14,2) AS rolling_13_week_avg
FROM weekly;

CREATE OR REPLACE VIEW v_account_premium AS
SELECT account, SUM(premium)::NUMERIC(14,2) AS total_premium
FROM trades
GROUP BY account;

CREATE OR REPLACE VIEW v_security_performance_live AS
SELECT
    t.security,
    SUM(t.premium)::NUMERIC(14,2) AS total_premium,
    COALESCE(sp.notes, '') AS notes
FROM trades t
LEFT JOIN security_performance sp ON sp.security = t.security
GROUP BY t.security, sp.notes;
