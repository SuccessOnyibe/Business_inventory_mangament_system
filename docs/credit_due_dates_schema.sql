-- Additive migration: existing invoices keep an unknown due date.
BEGIN;
CREATE TABLE credit_due_dates (
 order_id INTEGER PRIMARY KEY REFERENCES sale_orders(id),
 due_date DATE NOT NULL,
 version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
 updated_by INTEGER NOT NULL REFERENCES users(id),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE credit_due_date_changes (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 order_id INTEGER NOT NULL REFERENCES sale_orders(id),
 old_due_date DATE,
 due_date DATE NOT NULL,
 changed_by INTEGER NOT NULL REFERENCES users(id),
 created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX credit_due_dates_date_idx ON credit_due_dates(due_date);
COMMIT;
