-- Phase 1.8: separate open owned-share blocks from permanent block numbering.
-- Safe to run more than once.

CREATE TABLE IF NOT EXISTS block_sequence (
    account TEXT NOT NULL CHECK (account <> ''),
    security TEXT NOT NULL CHECK (security <> ''),
    next_block INTEGER NOT NULL CHECK (next_block > 0),
    PRIMARY KEY (account, security)
);

-- Remove any FK from trades.block_id to owned_shares. OwnedShares now means current/open blocks only.
DO $$
DECLARE
    r RECORD;
BEGIN
    FOR r IN
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'trades'::regclass
          AND confrelid = 'owned_shares'::regclass
          AND contype = 'f'
    LOOP
        EXECUTE format('ALTER TABLE trades DROP CONSTRAINT IF EXISTS %I', r.conname);
    END LOOP;
END $$;

-- Seed sequence rows from existing owned share blocks and trade history.
INSERT INTO block_sequence(account, security, next_block)
SELECT account, security, COALESCE(MAX(block), 0) + 1 AS next_block
FROM (
    SELECT account, security, block FROM owned_shares WHERE block > 0
    UNION ALL
    SELECT account, security, block FROM trades WHERE block > 0
) s
GROUP BY account, security
ON CONFLICT (account, security) DO UPDATE
SET next_block = GREATEST(block_sequence.next_block, EXCLUDED.next_block);

CREATE INDEX IF NOT EXISTS ix_block_sequence_account_security ON block_sequence(account, security);

CREATE OR REPLACE FUNCTION recalc_owned_share_block(p_block_id TEXT)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE owned_shares os
    SET total_premium = COALESCE((
            SELECT SUM(t.premium)::NUMERIC(14,2)
            FROM trades t
            WHERE t.block_id = p_block_id
        ), 0),
        net_gain = (
            os.current_value
            + os.realized_gains
            + COALESCE((
                SELECT SUM(t.premium)::NUMERIC(14,2)
                FROM trades t
                WHERE t.block_id = p_block_id
            ), 0)
            - os.invested_capital
        )::NUMERIC(14,2),
        roc = CASE
            WHEN os.invested_capital = 0 THEN 0
            ELSE (((
                os.current_value
                + os.realized_gains
                + COALESCE((
                    SELECT SUM(t.premium)::NUMERIC(14,2)
                    FROM trades t
                    WHERE t.block_id = p_block_id
                ), 0)
                - os.invested_capital
            ) / os.invested_capital) * 100)::NUMERIC(14,8)
        END
    WHERE os.block_id = p_block_id;
END;
$$;

CREATE OR REPLACE FUNCTION trg_recalc_owned_share_from_trades()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        PERFORM recalc_owned_share_block(NEW.block_id);
    END IF;

    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        PERFORM recalc_owned_share_block(OLD.block_id);
    END IF;

    RETURN COALESCE(NEW, OLD);
END;
$$;

DROP TRIGGER IF EXISTS trades_recalc_owned_share ON trades;
CREATE TRIGGER trades_recalc_owned_share
AFTER INSERT OR UPDATE OR DELETE ON trades
FOR EACH ROW EXECUTE FUNCTION trg_recalc_owned_share_from_trades();

CREATE OR REPLACE FUNCTION trg_recalc_owned_share_self()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM recalc_owned_share_block(NEW.block_id);
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS owned_share_recalc_self ON owned_shares;
CREATE TRIGGER owned_share_recalc_self
AFTER INSERT OR UPDATE OF invested_capital, current_value, realized_gains ON owned_shares
FOR EACH ROW EXECUTE FUNCTION trg_recalc_owned_share_self();

-- Recalculate existing open blocks once after migration.
SELECT recalc_owned_share_block(block_id) FROM owned_shares;
