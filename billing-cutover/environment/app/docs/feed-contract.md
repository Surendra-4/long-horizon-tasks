# Feed contract

Agreed with the upstream metering and payments teams. The reports rely on
every point below.

## Deliveries

One directory per calendar date (UTC), named `YYYY-MM-DD`. Dates are
consecutive and none is skipped. Every directory holds the same three files.
A file with nothing to say is still there and contains only its header line.

| file | columns |
|---|---|
| `usage.csv` | `id,version,event_date,cancelled,account_id,meter,units` |
| `plan_changes.csv` | `id,version,event_date,cancelled,account_id,plan` |
| `payments.csv` | `id,version,event_date,cancelled,account_id,amount_cents` |

`account_id`, `meter` and `plan` always name an entry in `config/`.
`config/accounts.csv` lists every account with its region, signup plan and
signup date. `units` and `amount_cents` are positive whole numbers. For a
plan change, `event_date` is the date the new plan takes effect.

## Rules

1. Late rows. A row with event date E is delivered only in the deliveries
   dated E, E+1, E+2 or E+3. Both ends are included: a row can show up on
   E+3, never on E+4 or later, and never before E. This covers the first time
   a record is delivered, every later version of it and every repeat.
2. Identity. Within one file a record is identified by `id`. Ids are not
   shared between files.
3. Versions. A record can be delivered in several versions. The row with the
   highest `version` is the record; all lower versions are ignored. Versions
   are positive whole numbers but not necessarily 1, 2, 3: gaps happen.
   Versions can arrive in any order, several of them in the same delivery,
   and a lower version can arrive after a higher one or never arrive at all.
   A new version never changes `id` or `event_date`. Any other column can
   change, including the account.
4. Cancellation. `cancelled` is 0 or 1 and is versioned like any other
   column. A record whose highest version has `cancelled=1` counts in no
   report. A later, higher version can set it back to 0.
5. Repeats. The same row (same `id` and `version`) can be delivered any
   number of times, in one file or across deliveries, and is identical every
   time. It counts once.
6. Order does not matter. Which delivery a row came in, and where it sits in
   its file, has no effect on any report.
7. Re-runs. A run uses the deliveries dated on or before its as-of date and
   nothing else. It can be repeated for the same date, or made for an earlier
   date, at any time and gives the same reports.

## What the feeds can contain

Upstream guarantees these limits; nothing outside them is ever delivered.

- Delivery dates and event dates lie between 2025-01-01 and 2030-12-31. An
  inbox holds at most 400 consecutive delivery dates, and no row has an event
  date before the first delivery date in it.
- `id` is 16 lowercase hex characters. `version` is between 1 and 9999.
- `account_id` is an account in `config/accounts.csv`, `meter` one of
  `meters` in `config/plans.json`, `plan` one of the plans there. An account
  can go without rows for any length of time, or have none at all.
- `units` is between 1 and 5,000,000 per record. `amount_cents` is between 1
  and 50,000,000 per record.
- For one account and event date there are at most 100 usage records, 10
  plan changes and 10 payments, counting each id once. Several plan changes
  of one account can carry the same event date, and so can several payments.
- A file never has more than 5,000 rows, versions and repeats included.
