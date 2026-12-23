"""Command line entry point."""
import argparse

from storeroll import dates
from storeroll import loader
from storeroll import refdata
from storeroll import reports
from storeroll import state
from storeroll import writer


def main(argv=None, default_config=None):
    parser = argparse.ArgumentParser(
        prog="rebuild", description="Rebuild all facility reports from the delivered feed files.")
    parser.add_argument("--inbox", required=True,
                        help="directory with one sub-directory per delivery date")
    parser.add_argument("--as-of", required=True, dest="as_of",
                        help="report date, YYYY-MM-DD; later deliveries are left out")
    parser.add_argument("--out", required=True, help="directory to write the report files to")
    parser.add_argument("--config", default=default_config,
                        help="directory with units.csv and tenants.csv")
    args = parser.parse_args(argv)
    if not dates.is_date(args.as_of):
        parser.error("--as-of must be a date like 2026-01-31")
    facility = refdata.load(args.config)
    current = state.State(loader.load(args.inbox, args.as_of), facility, dates.ordinal(args.as_of))
    for report in reports.active():
        writer.write_report(args.out, report.FILENAME, report.header(), report.build(current))
    return 0
