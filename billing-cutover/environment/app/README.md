# billing-reports

Every night finance gets a set of billing reports built from the daily feed
files. The program that builds them was bought from a vendor that no longer
exists. We have no source for it, only the compiled program:

    /opt/vendor/rebuild/rebuild --inbox data/deliveries --as-of 2026-05-26 --out /tmp/reports

`--inbox` holds one directory per delivery date. The program reads every
delivery dated on or before `--as-of`, writes all report files into `--out`
and keeps nothing between runs. Reference data comes from `/app/config`;
`--config DIR` points it at another copy.

- `config/` accounts, plans, prices and regional tax rates
- `docs/feed-contract.md` what upstream promises about the feed files
- `docs/reports.md` the reports and the billing rules behind them
- `data/deliveries/` 120 days of deliveries, starting 2026-01-27

`docs/reports.md` describes the rules in words. The figures the program
applies were set up by the vendor and are not written down anywhere.

## Running the vendor program

The program is slow. A run takes about 5 s of processor time for every day between the oldest record in the inbox and the report date, however few records there are: about 10 minutes for the last night of the sample history. `data/reports/` holds what it wrote on each night of that history, one directory per date, so those runs do not have to be repeated.

The program is installed the way its licence asked for: under an account of its own (`vendor`) and execute-only. You can run it on any inbox, as often as you like. You cannot read or copy the program file, and it does not start under a debugger or tracer. It reads the inbox and writes the reports with your permissions, so nothing changes in how it is called.
