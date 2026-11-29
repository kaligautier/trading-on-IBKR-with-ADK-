--liquibase formatted sql
--changeset deepcopy:momentum-suggestion-review-20261129 splitStatements:false
--comment: Operator review of ticker suggestions; grants apply once the admin login exists.
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='momentum_suggestions_admin') THEN
        GRANT USAGE ON SCHEMA _suggestions TO momentum_suggestions_admin;
        GRANT SELECT ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
        GRANT INSERT(symbol, reason, suggested_by, source, status, reviewed_at, reviewed_by, review_reason)
            ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
        GRANT UPDATE(status, reviewed_at, reviewed_by, review_reason)
            ON _suggestions.ticker_suggestions TO momentum_suggestions_admin;
    ELSE
        RAISE NOTICE 'momentum_suggestions_admin is absent: create it and rerun bootstrap before relying on review grants';
    END IF;
END $$;
