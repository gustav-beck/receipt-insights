-- How products are organised, coarse to fine:
--   category (Obst & Gemüse)  >  group (Zucchini)  >  product (Bio Zucchini)  >  receipt names
-- A product can have several receipt names, because Lidl shortens and renames
-- articles ("Sonnenbl.margarine", "Sonnenblumenmargar.").
--
-- Filled from catalog/products.csv by ingest/load_catalog.py, which replaces the
-- whole content on every run: the CSV file is the source of truth, not these tables.
-- Names are the keys, so they stay the same across reloads and can be used in URLs.

CREATE TABLE categories (
    name text PRIMARY KEY
);

-- "group" is a reserved word in SQL, hence product_groups.
CREATE TABLE product_groups (
    name     text PRIMARY KEY,
    category text NOT NULL REFERENCES categories
);

CREATE TABLE products (
    name          text PRIMARY KEY,
    product_group text NOT NULL REFERENCES product_groups
);

-- Which product a name on the receipt belongs to. Names that are not listed
-- here are new and still unsorted.
CREATE TABLE product_names (
    receipt_name text PRIMARY KEY,
    product      text NOT NULL REFERENCES products
);
