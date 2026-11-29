--liquibase formatted sql
--changeset deepcopy:momentum-suggestion-review-20261129
--preconditions onFail:CONTINUE onError:HALT
--precondition-sql-check expectedResult:1 SELECT count(*) FROM pg_roles WHERE rolname='momentum_suggestions_admin'
--comment: Operator review of ticker suggestions. Stays pending until the admin login exists.
GRANT USAGE ON SCHEMA _suggestions TO momentum_suggestions_admin;
GRANT SELECT ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
GRANT INSERT(symbol, reason, suggested_by, source, status, reviewed_at, reviewed_by, review_reason)
    ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
GRANT UPDATE(status, reviewed_at, reviewed_by, review_reason)
    ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
