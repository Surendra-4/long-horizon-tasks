# Feed contract

What the front desk and office systems promise about the files they deliver.
The reports depend on every point below.

## Files

Each delivery is a directory named after its date (`YYYY-MM-DD`) with two
CSV files, each with a header line:

| file | columns |
|---|---|
| `rentals.csv` | `id,version,event_date,cancelled,tenant,unit,kind,rent_cents` |
| `payments.csv` | `id,version,event_date,cancelled,tenant,amount_cents` |

In `rentals.csv`, `event_date` is the day of the move-in or move-out,
`tenant` a tenant in `config/tenants.csv` and `unit` a unit in
`config/units.csv`. `kind` is `IN` for a move-in and `OUT` for a move-out. A
transfer is recorded as a move-out of the old unit and a move-in to the new
one. `rent_cents` is the monthly rent agreed at a move-in, a positive whole
number of cents; it is 0 on a move-out.

In `payments.csv`, `event_date` is the day a tenant paid, `tenant` a tenant
in `config/tenants.csv` and `amount_cents` the amount paid, a positive whole
number of cents.

## Rules

1. Deliveries. There is one delivery per calendar date. Dates are
   consecutive, none is skipped. Every delivery has both files. A file with
   no rows for that day is still there and holds only its header line.
2. Row layout. Every row starts with `id`, `version`, `event_date`,
   `cancelled`, followed by the columns of its file.
3. Late rows. A row with event date E is delivered only in the deliveries
   dated E, E+1, E+2 or E+3. Both ends are included: it can show up on E+3,
   never on E+4 or later, and never before E. This holds for the first time a
   record is delivered, for every later version of it and for every repeat.
4. Versions and cancellation. Within one file a record is identified by
   `id`; ids are not shared between files. A record can be delivered in
   several versions and the row with the highest `version` is the record.
   Versions are positive whole numbers with gaps (not necessarily 1, 2, 3).
   They can arrive in any order, several in one delivery, and a lower version
   can arrive after a higher one or not at all. A version never changes `id`
   or `event_date`. Every other column can change, including the tenant and
   the unit. `cancelled` is 0 or 1 and is versioned like any other column: a
   record whose highest version has `cancelled=1` counts in no report, and a
   higher version can set it back to 0.
5. Repeated rows. The same row (same `id` and `version`) can be delivered
   any number of times, in one file or across deliveries. It is identical
   every time and counts once.
6. Order does not matter. Which delivery a row came in, and where it sits in
   its file, has no effect on any report.
7. As-of date. A run for date D uses the deliveries dated D or earlier and
   nothing else. It can be made for any date that has a delivery; deliveries
   dated after D may be present and are ignored.

## What the files can contain

- At most 400 consecutive delivery dates, all between 2026-01-01 and
  2029-12-31.
- `id` is 16 lowercase hexadecimal characters, `version` is 1 to 999.
- The front desk does not check its records against each other: a move-in
  can name a unit that is let to someone else, and a move-out can name a
  tenant who does not hold the unit.
- `rent_cents` is 0 to 1000000; `amount_cents` is 1 to 10000000.
- For one unit and event date there are at most 10 rentals; for one tenant
  and event date at most 10 payments. A delivery has at most 1000 rows per
  file.
