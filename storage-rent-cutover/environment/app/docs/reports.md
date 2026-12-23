# Reports

All reports are CSV with a header line and `\n` line endings. Money is whole
cents, counts are whole numbers. D is the as-of date of the run. Only current
records count: the highest version of each id, and not the ones whose
highest version is cancelled (see `feed-contract.md`).

A lease is one tenant's rental of one unit, from a move-in to the matching
move-out (or still running). A tenant can hold several units at once, and we
keep one account per tenant.

The sections below describe each report and the business rules behind it.
The rules are stated the way the facility knows them. The exact amounts,
percentages, periods, rounding and tie-breaks were chosen by the vendor and
are not written down anywhere.


## Leases and occupancy

- A unit is let to one tenant at a time, from the day of the move-in until
  the tenant moves out. A move-in to a unit that is let to someone else does
  not count, and neither does a move-out by a tenant who does not hold the
  unit. The records of one day are taken in a fixed order that does not
  depend on how they were delivered.
- A move-in by a tenant who moved out of a unit on the same day is a
  transfer, not a new rental.
- Occupancy is the share of a size class's units that are let, in basis
  points (10000 is every unit), rounded to a whole number.

### occupancy.csv

`date,size_class,units,occupied,free,occupancy_bp`

One row per date in the 14 days ending on D and per size class in
`config/units.csv`. `units` is the number of units of the class, `occupied`
the number let on the date, `free` the rest, `occupancy_bp` the
occupancy. Ordered by `date`, then `size_class` by name.


## Rent

Rent is charged per lease and calendar month, at the monthly rent agreed at
the move-in.

- A month in which the unit is let for only part of the time is prorated by
  days.
- A new rental gets a move-in discount on the rent of its first full
  calendar month.
- After any discount, the rent of a lease for a month is never below a
  minimum amount.
- A new rental pays a one-time administration fee in its first month.
- Every lease pays a protection fee for each month in which the unit is let
  to it.
- A lease that has run for a number of months has its rent raised from the
  following calendar month.

### rent_roll.csv

`month,tenant,unit,days,rent_cents,discount_cents,minimum_adjustment_cents,protection_cents,admin_fee_cents,total_cents`

Covers the month containing D and the two calendar months before it: one row
per lease with at least one let day in the month, up to D.

- `days`: the days of the month the unit was let to the lease, up to D.
- `rent_cents`: the rent for those days.
- `discount_cents`: the move-in discount, as a positive amount taken off.
- `minimum_adjustment_cents`: what was added to reach the minimum, 0 when
  nothing was.
- `protection_cents`, `admin_fee_cents`: the protection fee and the
  administration fee.
- `total_cents`: rent minus discount plus the other three columns.

Ordered by `month`, `tenant`, `unit`.


## Monthly statements

- Each calendar month is closed a few days after it ends, once late records
  are in, and the tenants' statements for it are issued that day. A tenant
  gets a statement for the month when one of its leases had a let day in the
  month, or when it has fees or charges to bill (see the later sections).
- The rent on a statement is the month's `total_cents` in rent_roll.csv,
  over all of the tenant's leases.
- A statement is due a fixed number of days after it is issued.
- The statement total is rounded to the currency step the facility bills in.
- The office watches the largest statements of the latest statement run in
  a short ranking.

### tenant_statements.csv

`month,tenant,issue_date,due_date,rent_cents,overlock_cents,late_fee_cents,removal_fee_cents,rounding_cents,total_cents,paid_cents,early_discount_cents,balance_cents,settled_date`

Every statement issued on or before D, for all months so far.

- `month`: the month the statement bills.
- `issue_date`, `due_date`: when it was issued and when it is due.
- `rent_cents`: the month's rent as above.
- `rounding_cents`: what rounding the total added; negative when it took
  something off.
- `total_cents`: the statement total, all of its components put together,
  after rounding.

The other columns are described in the sections below. Ordered by `month`,
`tenant`.

### top_tenants.csv

`rank,tenant,total_cents`

The largest statements of the most recently issued month, ranked by
statement total, `rank` 1 first. Only the header before the first
statements are issued.


## Payments

`payments.csv` carries the payments tenants make.

- A payment carries no statement reference. The program allocates each
  payment to the tenant's open statements itself, in a fixed order, and
  keeps money that no statement needs as credit on the account.
- A statement that is paid in full soon after it is issued earns an
  early-payment discount: the discount is written off and the statement
  counts as settled.
- Credit is used up automatically on the tenant's following statements.

In tenant_statements.csv:

- `paid_cents`: money applied to the statement so far, from payments and
  from credit.
- `early_discount_cents`: the early-payment discount granted, 0 when none.
- `balance_cents`: what is still owed on the statement.
- `settled_date`: the day the statement was settled in full, empty while it
  is open.

### payment_allocations.csv

`event_date,tenant,source,statement_month,applied_cents`

One row for every amount applied to a statement, for all history up to D.
`event_date` is the day it was applied, `source` the id of the payment, or
`credit` when credit on the account was used, `statement_month` the
statement it went to and `applied_cents` the amount. The part of a payment
that went to no statement has a row of its own with an empty
`statement_month`. Ordered by `event_date`, `tenant`, `source`,
`statement_month`.

### tenant_balances.csv

`tenant,billed_cents,paid_cents,early_discount_cents,balance_cents,credit_cents,not_due_cents,overdue_recent_cents,overdue_aged_cents,overdue_old_cents`

One row per tenant that has at least one statement or one payment.

- `billed_cents`: the totals of all its statements.
- `paid_cents`: money applied to its statements.
- `early_discount_cents`: early-payment discounts granted.
- `balance_cents`: what is still owed over all its statements.
- `credit_cents`: money paid that is not applied to any statement.

The last four columns are described under "Overdue statements". Ordered by
`tenant`.


## Overdue statements

A statement that still has a balance after its due date is overdue.

- Overdue balances are reported by how long they have been overdue.
- The office chases tenants in stages that follow the age of the oldest
  overdue statement. The stages are, in order of escalation, `none`,
  `reminder`, `warning`, `final_notice`.
- Very small overdue amounts are not chased.
- The ranking in top_tenants.csv lists only tenants in good standing.

In tenant_balances.csv, `not_due_cents`, `overdue_recent_cents`,
`overdue_aged_cents` and `overdue_old_cents` together make up
`balance_cents`: what is not yet due, recently overdue, overdue for a while,
and long overdue.

### collections.csv

`tenant,overdue_cents,oldest_due_date,days_overdue,stage`

One row per tenant with an overdue balance on D.

- `overdue_cents`: the balance of its overdue statements together.
- `oldest_due_date`: the due date of the oldest of them.
- `days_overdue`: the number of days from that date to D.
- `stage`: the stage reached.

Ordered by `tenant`.


## Late fees

- A statement that stays unpaid after its due date is charged a late fee
  once a grace period has passed, and again at regular intervals for as long
  as it has a balance.
- The fee is a percentage of what is still owed on that statement, with a
  minimum amount.
- The fees charged against one statement are capped in proportion to the
  size of that statement.
- Late fees are not collected on their own. They are put on the tenant's
  next statement, and a tenant with fees to bill but no let day in the month
  gets a statement for the fees alone.

In tenant_statements.csv, `late_fee_cents` is the late fees billed on the
statement. They are part of `total_cents`.

### late_fees.csv

`assessed_date,tenant,statement_month,days_overdue,open_balance_cents,fee_cents,billed_month`

One row per late fee, for all history up to D.

- `assessed_date`: the day the fee was charged.
- `statement_month`: the statement it was charged against.
- `days_overdue`: how many days that statement was overdue on that day.
- `open_balance_cents`: the balance of that statement when the fee was
  charged.
- `fee_cents`: the fee.
- `billed_month`: the month of the statement that carries the fee, empty as
  long as it has not been billed.

Ordered by `assessed_date`, `tenant`, `statement_month`.


## Overlocks

- A tenant who is far enough behind with payments, for long enough, has the
  units overlocked: the facility puts its own lock on them.
- The overlock is removed once the tenant has paid the overdue balance down
  far enough.
- While a tenant is overlocked its stage in collections.csv is `overlocked`,
  and it is not in good standing for top_tenants.csv.
- Each removal of an overlock costs a fixed fee, billed on the tenant's next
  statement. Like a late fee it is billed even when the tenant had no let
  day in the month.

In tenant_statements.csv, `removal_fee_cents` is the removal fees billed on
the statement. They are part of `total_cents`.

### overlock_status.csv

`tenant,status,from_date,to_date`

The status history of every tenant that has a lease or a payment on record,
one row per period. `status` is `active` or `overlocked`. `from_date` and
`to_date` are the first and the last day of the period; `to_date` is empty
for a period that has not ended. A tenant's first period starts on the day
of its first move-in or payment. Ordered by `tenant`, `from_date`.


## Overlock charges

- Rent keeps running while units are overlocked. On top of it the facility
  charges an overlock charge for the units the tenant holds, by the day of
  the overlock.

In tenant_statements.csv, `overlock_cents` is the overlock charges for the
statement's month. They are part of `total_cents`.
