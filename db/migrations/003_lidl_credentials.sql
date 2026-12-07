-- The current Lidl Plus refresh token. Lidl may hand out a new one whenever the
-- export logs in, and the old one then stops working, so the export keeps the
-- latest one here instead of in a (read-only) config file or secret.
CREATE TABLE lidl_credentials (
    -- Always true: the table can only ever hold this one row.
    id             boolean PRIMARY KEY DEFAULT true CHECK (id),
    refresh_token  text NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now()
);
