-- Parsed receipts. Everything here is derived from raw_receipts and can be
-- rebuilt: delete a receipt and its items and discounts go with it.

CREATE TABLE stores (
    id           text PRIMARY KEY,                   -- Lidl's store ID
    name         text NOT NULL,
    address      text,
    postal_code  text,
    locality     text
);

CREATE TABLE receipts (
    id              text PRIMARY KEY REFERENCES raw_receipts (id) ON DELETE CASCADE,
    store_id        text NOT NULL REFERENCES stores (id),
    purchased_at    timestamptz NOT NULL,
    total           numeric(10, 2) NOT NULL,           -- amount paid
    ticket_type     text NOT NULL                      -- NATIVE (until 2023) or HTML
);

CREATE TABLE receipt_items (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_id      text NOT NULL REFERENCES receipts (id) ON DELETE CASCADE,
    line_no         integer NOT NULL,                  -- position on the receipt
    -- article: something bought; deposit_return: bottles brought back.
    kind            text NOT NULL CHECK (kind IN ('article', 'deposit_return')),
    name            text NOT NULL,
    -- ean/plu on NATIVE receipts, Lidl's own article ID on HTML receipts.
    article_code    text,
    code_type       text CHECK (code_type IN ('ean', 'plu', 'lidl')),
    quantity        numeric(10, 3),                    -- pieces, or kg for weighed items
    is_weight       boolean NOT NULL DEFAULT false,
    unit_price      numeric(10, 2),                    -- per piece or per kg
    original_price  numeric(10, 2) NOT NULL,           -- before discounts
    discount        numeric(10, 2) NOT NULL DEFAULT 0, -- sum of item_discounts
    net_price       numeric(10, 2) GENERATED ALWAYS AS (original_price - discount) STORED,
    deposit         numeric(10, 2) NOT NULL DEFAULT 0, -- bottle deposit; negative when returned
    tax_group       text,
    UNIQUE (receipt_id, line_no)
);

-- Each discount on an item, so savings can be split by kind
-- (Lidl Plus, price advantage, reduced goods, ...).
CREATE TABLE item_discounts (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id      bigint NOT NULL REFERENCES receipt_items (id) ON DELETE CASCADE,
    description  text NOT NULL,
    amount       numeric(10, 2) NOT NULL               -- positive: how much cheaper
);

CREATE INDEX ON item_discounts (item_id);
