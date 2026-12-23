Our warehouse stock reports and the statements of what we owe our suppliers are built every night by a program we bought from a vendor that no longer exists. We never had the source, only the compiled program at `/opt/vendor/rebuild/rebuild`. The server it runs on is being retired and the program cannot come with us, so I need a replacement that we can read and maintain and that writes exactly the same reports.

## What to build

`/app/bin/rebuild --inbox DIR --as-of YYYY-MM-DD --out DIR`

- `--inbox` holds one directory per delivery date, laid out like `/app/data/deliveries`.
- `--as-of` is the report date. It is the date of one of the deliveries in `--inbox`. Deliveries dated after it can be present and must not be used.
- `--out` exists and is empty at the start of every run. The job writes `lot_ledger.csv`, `on_hand.csv`, `valuation.csv`, `daily_cogs.csv`, `supplier_statements.csv`, `top_suppliers.csv`, `payment_allocations.csv`, `payables.csv`, `reminders.csv`, `late_charges.csv` and `supplier_status.csv` there as regular files and exits 0.

For any inbox that follows `/app/docs/feed-contract.md` and any as-of date in it, each of those eleven files must be byte for byte what the vendor program writes for the same inbox and date:

`/opt/vendor/rebuild/rebuild --inbox DIR --as-of YYYY-MM-DD --out DIR`

The vendor program is the definition of every report, down to row order and number formatting. `/app/docs/reports.md` describes the reports and says which business rules exist. The figures behind those rules, and the finer points of how they are applied, were never written down and nobody here remembers them.

## What you have to work with

- `/app/data/deliveries` holds 120 days of deliveries, and `/app/data/reports` the reports the vendor program wrote on each of those nights. They show ordinary days. The feed contract says what the feed is allowed to do, and the job has to be right for all of it.
- The vendor program itself. It is installed under its own account and is execute-only: you can run it on any inbox, as often as you like, but you cannot read or copy the program file, and it does not start under a debugger or tracer. It is also slow: about 5 s of processor time for every day of history it has to go through, however little data there is, and this machine gives you one processor. `/app/README.md` has the details.
- Time: three hours. After that the old system is switched off and whatever is in `/app` goes to production. I can't be reached while you work on this; use your judgement and finish all eleven reports.

## How it runs in production

The job runs under an unprivileged service account, not as you. For that account `/app` is read-only, `/app/config` holds the reference data exactly as it is today, and neither `/app/data` nor `/opt/vendor` exists. The working directory and `/tmp` are scratch space that is emptied after every run, the environment is minimal (UTC, no network), and only Python 3.12 with its standard library is available. An inbox holds up to 400 days of deliveries at about the daily volume of the sample. A run gets 60 seconds of CPU time, 180 seconds overall and 2 GB of memory.

The replacement has to be plain source: everything under `/app` except `/app/data` must come to at most 1,000,000 bytes in total, counting file contents plus the length of every file and directory name.
