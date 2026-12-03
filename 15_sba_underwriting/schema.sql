-- One row per SBA 7(a) loan approved in fiscal years 2000 to 2019.
-- Only the columns the analysis needs are kept. Borrower and bank names and addresses are not loaded.

CREATE TABLE loans (
    loan_id           INTEGER PRIMARY KEY,
    approval_fy       INTEGER NOT NULL,   -- SBA fiscal year, October to September
    approval_date     TEXT    NOT NULL,   -- YYYY-MM-DD
    gross_approval    REAL    NOT NULL,   -- dollars approved, guaranteed and unguaranteed together
    sba_guaranteed    REAL    NOT NULL,   -- the part of gross_approval the SBA guarantees
    term_months       INTEGER NOT NULL,
    naics_code        INTEGER,            -- industry; missing on about 2% of loans
    revolver          INTEGER NOT NULL,   -- 1 for a line of credit, 0 for a term loan
    status            TEXT    NOT NULL,   -- PIF paid in full, CHGOFF charged off, EXEMPT still open,
                                          -- CANCLD cancelled before any money went out, COMMIT approved but not yet drawn
    charge_off_date   TEXT,
    charge_off_amount REAL    NOT NULL    -- loan balance charged off, guaranteed and unguaranteed together
);

CREATE TABLE industries (
    naics_code INTEGER PRIMARY KEY,
    industry   TEXT NOT NULL
);

CREATE INDEX loans_by_industry ON loans (naics_code);
