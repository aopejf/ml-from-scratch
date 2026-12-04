"""
Load the SBA loan files into a SQLite database: data/sba.db

    python load_data.py

Run get_data.py first. Only the columns the analysis uses are loaded. The borrower's and the bank's names and
addresses stay in the CSV files.
"""

import sqlite3
from pathlib import Path

import pandas as pd

HERE = Path(__file__).parent
COLUMNS = {"ApprovalFY": "approval_fy", "ApprovalDate": "approval_date", "GrossApproval": "gross_approval",
           "SBAGuaranteedApproval": "sba_guaranteed", "TermInMonths": "term_months", "NaicsCode": "naics_code",
           "NaicsDescription": "industry", "RevolverStatus": "revolver", "LoanStatus": "status",
           "ChargeOffDate": "charge_off_date", "GrossChargeOffAmount": "charge_off_amount"}


def read(path):
    """One SBA file with our column names. The file writes paid in full as 'P I F' and a revolver as 'Y'."""
    # latin-1 reads any byte, and the only accented text is in the name columns we skip.
    loans = pd.read_csv(path, usecols=list(COLUMNS), encoding="latin-1", low_memory=False).rename(columns=COLUMNS)
    loans["status"] = loans.status.str.replace(" ", "")
    loans["industry"] = loans.industry.str.strip('"')
    loans["revolver"] = (loans.revolver == "Y").astype(int)
    loans["naics_code"] = loans.naics_code.astype("Int64")
    loans["term_months"] = loans.term_months.astype(int)
    return loans


def build(csv_paths, database):
    """Write the loans, the industry names and the views to a new database. Returns the number of loans."""
    loans = pd.concat([read(path) for path in csv_paths], ignore_index=True)
    loans.index.name = "loan_id"
    # A code's wording changed over the years. Keep the wording used most often.
    industries = loans.dropna(subset=["naics_code", "industry"]).groupby("naics_code").industry.agg(lambda names: names.mode()[0])
    Path(database).unlink(missing_ok=True)
    db = sqlite3.connect(database)
    db.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    loans.drop(columns="industry").to_sql("loans", db, if_exists="append")
    industries.to_sql("industries", db, if_exists="append")
    db.executescript((HERE / "views.sql").read_text(encoding="utf-8"))
    db.commit()
    db.close()
    return len(loans)


if __name__ == "__main__":
    files = sorted((HERE / "data").glob("FOIA_7a_FY*.csv"))
    if len(files) < 2:
        raise SystemExit("The SBA files are missing from data/. Run: python get_data.py")
    count = build(files, HERE / "data" / "sba.db")
    print(f"Loaded {count:,} loans from {len(files)} files into data/sba.db")
