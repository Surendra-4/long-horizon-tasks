# stock-and-payables-reports

The warehouse stock reports and the supplier account reports are produced
every night by a program bought from a vendor that no longer exists. We have
no source code, only the compiled program:

    /opt/vendor/rebuild/rebuild --inbox data/deliveries --as-of 2026-09-28 --out /tmp/reports

It reads the reference data in `config/` and every delivery directory under
`--inbox` dated on or before `--as-of`, and writes the report files into
`--out`. It keeps nothing between runs: the same deliveries and date always
give the same files.

- `config/` warehouses, and SKUs with the supplier each one is bought from
- `docs/feed-contract.md` what the warehouse system and accounts payable promise about the feed files
- `docs/reports.md` what the reports contain and the business rules behind them, as far as they were ever written down
- `data/deliveries/` the delivery history we still have

The business rules in `docs/reports.md` are described the way the business
knows them. The exact figures behind them (limits, percentages, periods,
rounding) live only inside the vendor program.

## Running the vendor program

The program is slow. A run takes about 5 s of processor time for every day between the oldest record in the inbox and the report date, however few records there are: about 10 minutes for the last night of the sample history. `data/reports/` holds what it wrote on each night of that history, one directory per date, so those runs do not have to be repeated.

The program is installed the way its licence asked for: under an account of its own (`vendor`) and execute-only. You can run it on any inbox, as often as you like. You cannot read or copy the program file, and it does not start under a debugger or tracer. It reads the inbox and writes the reports with your permissions, so nothing changes in how it is called.
