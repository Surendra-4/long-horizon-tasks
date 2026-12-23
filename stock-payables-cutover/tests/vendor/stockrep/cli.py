"""Command line of the stock and payables report rebuild."""
import argparse

from stockrep import accounts
from stockrep import dates
from stockrep import edition
from stockrep import ledger
from stockrep import loader
from stockrep import refdata
from stockrep import reports
from stockrep import writer


def build_book(inbox, as_of, ref):
    book = ledger.run(loader.load_movements(inbox, as_of), ref, as_of)
    if edition.DEPTH >= 3:
        book.accounts = accounts.run(book.received, loader.load_payments(inbox, as_of), ref,
                                     dates.to_ordinal(as_of))
    return book


def main(argv=None, default_config=None):
    parser = argparse.ArgumentParser(
        prog="rebuild", description="Rebuild all stock and payables reports from the delivered feed files.")
    parser.add_argument("--inbox", required=True,
                        help="directory with one sub-directory per delivery date")
    parser.add_argument("--as-of", required=True, dest="as_of",
                        help="report date, YYYY-MM-DD; later deliveries are left out")
    parser.add_argument("--out", required=True, help="directory to write the report files to")
    parser.add_argument("--config", default=default_config,
                        help="directory with warehouses.csv and skus.csv")
    args = parser.parse_args(argv)
    ref = refdata.load(args.config)
    book = build_book(args.inbox, args.as_of, ref)
    for report in reports.active():
        writer.write_report(args.out, report.FILENAME, report.header(), report.build(book, args.as_of))
    return 0
