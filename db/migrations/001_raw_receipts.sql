-- Receipts exactly as the Lidl Plus API returned them. This is the source of
-- truth: every other table is derived from it and can be rebuilt by parsing
-- these rows again.
CREATE TABLE raw_receipts (
    id          text PRIMARY KEY,                    -- Lidl's receipt ID
    payload     jsonb NOT NULL,                      -- the full API response
    fetched_at  timestamptz NOT NULL DEFAULT now(),  -- when it was downloaded
    -- new: not parsed yet; imported: parsed into receipts/receipt_items;
    -- quarantined: parsing failed or items do not add up to the total.
    status      text NOT NULL DEFAULT 'new'
                CHECK (status IN ('new', 'imported', 'quarantined')),
    error       text                                 -- why it was quarantined
);
