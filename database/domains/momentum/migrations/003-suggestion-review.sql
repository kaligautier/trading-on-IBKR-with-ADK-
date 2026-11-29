--liquibase formatted sql
--changeset deepcopy:momentum-suggestion-review-20261129
--comment: Operator review of ticker suggestions through momentum-admin-api.
GRANT USAGE ON SCHEMA _suggestions TO momentum_suggestions_admin;
GRANT SELECT ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
GRANT INSERT(symbol, reason, suggested_by, source, status, reviewed_at, reviewed_by, review_reason)
    ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
GRANT UPDATE(status, reviewed_at, reviewed_by, review_reason)
    ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
