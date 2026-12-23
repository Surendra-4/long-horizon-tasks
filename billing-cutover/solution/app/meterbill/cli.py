"""Command line entry point."""
import argparse
import sys

from meterbill import catalog as catalog_module
from meterbill import dates
from meterbill import loader
from meterbill import reports
from meterbill import writer


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="rebuild",
        description="Rebuild all billing reports from the delivered feed files.")
    parser.add_argument("--inbox", required=True,
                        help="directory holding one sub-directory per delivery date")
    parser.add_argument("--as-of", required=True, dest="as_of",
                        help="report date (YYYY-MM-DD); later deliveries are ignored")
    parser.add_argument("--out", required=True,
                        help="directory the report files are written to")
    parser.add_argument("--config", default=None,
                        help="directory with accounts, plans and regions")
    args = parser.parse_args(argv)
    if not dates.is_date(args.as_of):
        parser.error("--as-of must be a date like 2026-01-31")
    return args


def main(argv=None):
    args = parse_args(argv)
    config_dir = args.config
    if config_dir is None:
        config_dir = catalog_module.default_dir(sys.argv[0])
    catalog = catalog_module.load(config_dir)
    feeds = loader.load(args.inbox, args.as_of)
    for filename, header, rows in reports.build(feeds, catalog, dates.ordinal(args.as_of)):
        writer.write_report(args.out, filename, header, rows)
    return 0
