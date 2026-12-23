# Reports

What the nightly program writes, and the billing rules behind it. These notes
were put together by finance operations. They say which rules exist and what
each column means. The figures the program applies (thresholds, rates,
periods and the like) were set up by the vendor and are not recorded here.

## Conventions

- Every report is a CSV file with a header line and `\n` line endings. A
  report with nothing to show still has its header line.
- D is the as-of date of the run. The program knows nothing dated after D.
- Only current records count: the highest version of each id, and not the
  ones whose highest version is cancelled (see feed-contract.md).
- Money is in whole cents. Units and counts are whole numbers. Nothing in the
  reports has a fraction.
- Dates are written `YYYY-MM-DD`, months `YYYY-MM`. A value that does not
  apply is an empty field.
- "Ordered by" always means ascending.


## Rating

Usage is rated per account, calendar month and meter. Every plan in
`config/plans.json` gives an allowance per meter (`included_units`) and a
price for usage above it (`rate_cents_per_1000_units`). Usage above the
allowance is overage, and only overage is charged.

- An account starts on `signup_plan` from `config/accounts.csv` and moves to
  other plans through plan changes. A month is rated on one plan, also when
  the plan changed during it.
- Accounts that signed up before an old price-list change keep a larger
  allowance than their plan gives today (`signup_date` in
  `config/accounts.csv`).
- Storage records are readings of how much is stored, not amounts consumed,
  so storage is not added up like the other meters: it is measured by its
  daily peak.
- Egress overage is billed in whole blocks.
- API overage gets cheaper per unit as it grows, in steps.
- Each meter line is charged in whole cents.
- During the month an account that comes close to an allowance, or goes past
  it, is flagged with an alert level. The levels are, in rising order,
  `notice`, `limit`, `excess`.
- An account that has had no usage for some time is treated as lapsed. When
  it has usage again it counts as returning.

A month stays open for a few days after it ends, so that late usage can
still come in. Then it is closed for billing and its rated figures no longer
change.

### daily_usage.csv

`event_date,meter,units,events,accounts`

One row per event date in the 14 days ending on D and per meter that has
usage records on that date. `units` is the plain total of the `units` column
of those records, for every meter including storage. `events` is the number
of records, `accounts` the number of different accounts. Ordered by
`event_date`, then `meter` by name.

### account_activity.csv

`date,active,new,returning,lapsed`

Always 14 rows, one per date in the 14 days ending on D, oldest first.

- `active`: accounts with usage on the date.
- `new`: accounts whose first usage ever is on the date.
- `returning`: accounts with usage on the date that had lapsed before it.
- `lapsed`: accounts that became lapsed on the date.

### rated_usage.csv

`month,account_id,meter,state,plan,units,allowance_units,billable_units,charge_cents`

Covers the month containing D and the two calendar months before it. For
every account with usage in one of these months there is one row per meter,
also for the meters it did not use that month.

- `state`: `open` while the month has not been closed for billing, `billed`
  from the day it is closed.
- `plan`: the plan the month is rated on.
- `units`: the month's usage on the meter, as measured for billing.
- `allowance_units`: the account's allowance for the meter.
- `billable_units`: the overage that is charged.
- `charge_cents`: the charge for the line.

Ordered by `month`, `account_id`, then meter in the order of `meters` in
`config/plans.json`.

### usage_alerts.csv

`account_id,meter,units,allowance_units,level`

For the month containing D: one row per account and meter that has reached
an alert level. `units` and `allowance_units` are the same figures as in
rated_usage.csv, `level` is the highest level reached. Ordered by
`account_id`, then meter in the order of `meters` in `config/plans.json`.


## Invoicing

- Each month is closed a few days after it ends, once late usage is in, and
  the invoices for it are issued that day. An account with usage in the month
  gets one invoice for it.
- An invoice is due a fixed number of days after it is issued.
- An invoice for a month with usage carries the plan's monthly base fee. If
  the account changed plan during the month the base fee is split between
  the plans by days.
- Large monthly usage charges earn a volume discount, in several steps.
- There is a minimum monthly charge: an invoice with usage that comes out
  below it is raised to it.
- Tax is charged at the rate of the account's region (`tax_bp` in
  `config/regions.json`).
- The invoice total is rounded to the currency step the company bills in.
- Finance watches the largest accounts of the latest invoice run in a short
  ranking.

### invoices.csv

`month,account_id,plan,issue_date,due_date,base_fee_cents,usage_cents,discount_cents,minimum_adjustment_cents,tax_cents,rounding_cents,total_cents`

Every invoice issued on or before D, for all months so far.

- `month`: the month the invoice bills.
- `plan`: the plan the month was rated on.
- `issue_date`, `due_date`: when the invoice was issued and when it is due.
- `base_fee_cents`: the base fee charged.
- `usage_cents`: the month's meter charges together (`charge_cents` in
  rated_usage.csv).
- `discount_cents`: the volume discount, as a positive amount taken off.
- `minimum_adjustment_cents`: what was added to reach the minimum charge, 0
  when nothing was.
- `tax_cents`: the tax charged.
- `rounding_cents`: what rounding the total added; negative when it took
  something off.
- `total_cents`: the invoice total, all components of the invoice put
  together, after rounding.

Ordered by `month`, `account_id`.

### top_accounts.csv

`rank,account_id,total_cents`

The largest accounts of the most recently issued month, ranked by invoice
total, `rank` 1 first. Only the header before the first invoices are issued.


## Payments

- Payments carry no invoice reference. The program allocates each payment to
  the account's open invoices itself, in a fixed order, and keeps money that
  no invoice needs as credit on the account.
- An invoice that is paid in full soon after it is issued earns an
  early-payment discount: the discount is written off and the invoice counts
  as settled.
- Credit is used up automatically on the account's following invoices.

This adds the columns `paid_cents,early_discount_cents,balance_cents,settled_date`
to invoices.csv, after the existing ones:

- `paid_cents`: money applied to the invoice so far, from payments and from
  credit.
- `early_discount_cents`: the early-payment discount granted, 0 when none.
- `balance_cents`: what is still owed on the invoice.
- `settled_date`: the day the invoice was settled in full, empty while it is
  open.

### payment_allocations.csv

`event_date,account_id,source,invoice_month,applied_cents`

One row for every amount applied to an invoice, for all history up to D.
`event_date` is the day it was applied, `source` the id of the payment, or
`credit` when credit on the account was used, `invoice_month` the invoice it
went to and `applied_cents` the amount. The part of a payment that went to no
invoice has a row of its own with an empty `invoice_month`. Ordered by
`event_date`, `account_id`, `source`, `invoice_month`.

### receivables.csv

`account_id,invoiced_cents,paid_cents,early_discount_cents,balance_cents,credit_cents`

One row per account that has at least one invoice or one payment.

- `invoiced_cents`: the totals of all its invoices.
- `paid_cents`: money applied to its invoices.
- `early_discount_cents`: early-payment discounts granted.
- `balance_cents`: what is still owed over all its invoices.
- `credit_cents`: money received that is not applied to any invoice.

Ordered by `account_id`.


## Ageing and dunning

An invoice that still has a balance after its due date is overdue.

- Overdue balances are reported by how long they have been overdue.
- Accounts with overdue invoices are chased in stages that follow the age of
  the oldest overdue invoice. The stages are, in order of escalation, `none`,
  `reminder`, `warning`, `final_notice`.
- Very small overdue amounts are not chased.
- The ranking in top_accounts.csv lists only accounts in good standing.

This adds the columns `not_due_cents,overdue_recent_cents,overdue_aged_cents,overdue_old_cents`
to receivables.csv, after the existing ones. Together they make up
`balance_cents`: what is not yet due, recently overdue, overdue for a while,
and long overdue.

### dunning.csv

`account_id,overdue_cents,oldest_due_date,days_overdue,stage`

One row per account that has an overdue balance on D.

- `overdue_cents`: the balance of its overdue invoices together.
- `oldest_due_date`: the due date of the oldest of them.
- `days_overdue`: the number of days from that date to D.
- `stage`: the dunning stage.

Ordered by `account_id`.


## Late fees

- An invoice that stays unpaid after its due date is charged a late fee once
  a grace period has passed, and again at regular intervals for as long as it
  has a balance.
- The fee is a percentage of what is still owed on that invoice, with a
  minimum amount.
- The fees charged against one invoice are capped in proportion to the size
  of that invoice.
- Late fees are not collected on their own. They are put on the next invoice
  issued to the account, and an account that has fees to bill but no usage in
  the month gets an invoice for the fees alone.

This adds the column `late_fee_cents` to invoices.csv, after the existing
ones: the late fees billed on this invoice. They are part of `total_cents`.

### late_fees.csv

`assessed_date,account_id,invoice_month,days_overdue,open_balance_cents,fee_cents,billed_month`

One row per late fee charged, for all history up to D.

- `assessed_date`: the day the fee was charged.
- `invoice_month`: the invoice it was charged against.
- `days_overdue`: how many days that invoice was overdue on that day.
- `open_balance_cents`: the balance of that invoice when the fee was
  charged.
- `fee_cents`: the fee.
- `billed_month`: the month of the invoice that carries the fee, empty as
  long as the fee has not been billed.

Ordered by `assessed_date`, `account_id`, `invoice_month`.


## Suspension

- An account that is far enough behind with its payments, for long enough,
  is suspended.
- A suspended account is reactivated once it has paid its overdue balance
  down far enough.
- While an account is suspended its stage in dunning.csv is `suspended`, and
  it is not in good standing for top_accounts.csv.

### account_status.csv

`account_id,status,from_date,to_date`

The status history of every account that has usage or a payment on record,
one row per period. `status` is `active` or `suspended`. `from_date` and
`to_date` are the first and the last day of the period; `to_date` is empty
for a period that has not ended. An account's first period starts on the day
of its first usage or payment. Ordered by `account_id`, `from_date`.


## Usage during suspension

- Service is not cut off during a suspension, so a suspended account can
  still have usage. That usage is rated apart from the rest, at a penalty
  rate and without the terms that normal usage gets.
- Charges for suspended usage earn no volume discount.
- Each reactivation costs a fixed fee, billed on the account's next invoice.
  Like a late fee it is billed even when the account has no usage in the
  month.

This adds the columns `suspended_units,suspended_cents` to rated_usage.csv,
after the existing ones: the meter's usage on the days the account was
suspended, and the charge for it. With them, `units`, `billable_units` and
`charge_cents` in that file, and `units` in usage_alerts.csv, cover the days
the account was not suspended.

It also adds the columns `suspended_usage_cents,reactivation_fee_cents` to
invoices.csv, after the existing ones: the month's charges for suspended
usage (`suspended_cents` in rated_usage.csv), and the reactivation fees
billed on this invoice. Both are part of `total_cents`.


## Loyalty

- Accounts that settle their invoices on time, invoice after invoice, earn a
  loyalty tier. The tiers are `none`, `silver`, `gold`. The tier is reviewed
  each time invoices are issued; an invoice that was settled late or is still
  open costs the account its run.
- A tier lowers the price of metered usage.
- Gold accounts get longer payment terms.

This adds the column `tier` to rated_usage.csv (the tier the month is rated
with) and to invoices.csv (the tier the account held when the invoice was
issued), in both files after the existing columns.

### loyalty.csv

`account_id,tier,streak,invoices,on_time,late,open`

One row per account that has been invoiced.

- `tier`, `streak`: the tier from the latest review and the run of on-time
  invoices it rests on.
- `invoices`: the number of invoices issued to the account.
- `on_time`: how many of them were settled on time.
- `late`: how many were settled late.
- `open`: how many are not settled on D.

Ordered by `account_id`.
