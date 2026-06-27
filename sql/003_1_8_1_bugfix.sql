-- Phase 1.8.1 bugfix cleanup.
-- Safe to run multiple times.

-- The app user needs access to the 1.8 block sequence table.
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE block_sequence TO options_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO options_app;

-- Defensive cleanup: the app now calculates/updates owned-share totals explicitly/read-only views.
DROP TRIGGER IF EXISTS trades_recalc_owned_share ON trades;
DROP TRIGGER IF EXISTS owned_share_recalc_self ON owned_shares;
