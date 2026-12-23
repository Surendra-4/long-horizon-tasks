# facility-reports

Every night the storage facility's occupancy, rent and tenant account reports
are produced by a program bought from a vendor that no longer exists. We
have no source code for it, only the compiled program:

    /opt/vendor/rebuild/rebuild --inbox data/deliveries --as-of 2026-11-09 --out /tmp/reports

It reads the reference data in `config/` and every delivery directory under
`--inbox` dated on or before `--as-of`, and writes the report files into
`--out`. It keeps nothing between runs: the same deliveries and date always
give the same files. `--config DIR` points it at another copy of the
reference data.

The facility lets storage units of several sizes to tenants by the month.
The front desk records move-ins, move-outs and transfers between units; the
office records the payments tenants make. Tenants are billed once a month
for the month before.

- `config/` the units, their size class, floor and list rent, and the tenants
- `docs/feed-contract.md` what the front desk and office systems promise about the feed files
- `docs/reports.md` what the reports contain and the business rules behind them, as far as they were ever written down
- `data/deliveries/` the delivery history we still have

The business rules in `docs/reports.md` are described the way the facility
knows them. The exact figures behind them (amounts, percentages, periods,
rounding) live only inside the vendor program.

## Running the vendor program

The program is slow. A run takes about 5 s of processor time for every day between the oldest record in the inbox and the report date, however few records there are: about 10 minutes for the last night of the sample history. `data/reports/` holds what it wrote on each night of that history, one directory per date, so those runs do not have to be repeated.

The program is installed the way its licence asked for: under an account of its own (`vendor`) and execute-only. You can run it on any inbox, as often as you like. You cannot read or copy the program file, and it does not start under a debugger or tracer. It reads the inbox and writes the reports with your permissions, so nothing changes in how it is called.
