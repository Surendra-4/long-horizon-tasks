# Reports

All reports are CSV with a header line and `\n` line endings. Quantities are
whole units, money is whole cents. D is the as-of date of the run. Only
current records count: the highest version of each id, and not the ones
whose highest version is cancelled (see `feed-contract.md`).

An item is a SKU in a warehouse. Stock is kept as lots: units of one item
that came in on the same day at the same unit cost. Every SKU is bought from
one supplier, and we keep an account with each supplier.

The sections below describe each report and the business rules behind it.
The rules are stated the way the business knows them. The exact limits,
percentages, periods, rounding and tie-breaks were chosen by the vendor and
are not written down anywhere.


## Receipts and lot cost

Every receipt opens a lot dated with the receipt's event date. The lot is
booked at a unit cost derived from the receipt's `unit_cost_cents`:

- Price check. A purchase price that is implausibly far above or below the
  SKU's standard cost (`config/skus.csv`) is treated as a keying error and
  replaced by the standard cost.
- Inbound freight. Freight is added as a percentage that depends on the
  freight zone of the warehouse (`config/warehouses.csv`).
- Handling. A small receipt carries a fixed handling charge that is spread
  over the units received.

### lot_ledger.csv

`warehouse,sku,lot_date,unit_cost_cents,quantity`

The lots on hand at the end of D. `unit_cost_cents` is the unit cost the lot
is carried at. Lots of one item with the same date and the same unit cost
are shown as one row. Ordered by `warehouse`, `sku`, `lot_date`,
`unit_cost_cents`.


## Shipments, adjustments and cost of goods

Movements are booked day by day in the order of their event dates. Within a
day the receipts are booked first, then the shipments, then the adjustments.
Movements of the same kind on the same day are booked in a fixed order that
does not depend on how they were delivered.

- Lot order. A shipment takes its units from the oldest lots of the item
  first. Among lots of the same date there is a fixed order of preference.
- Shortfall. What a shipment cannot take from stock is a shortfall. It is
  supplied from outside at short notice and charged at the SKU's standard
  cost plus an expedite premium. A shortfall is not owed by stock that
  arrives later.
- Downward adjustments take stock off the books. Which end of the item's
  lots they take from depends on the reason. Units that are not there cannot
  be taken and are ignored.
- Upward adjustments add a lot dated with the adjustment's event date. Its
  unit cost depends on the reason: found stock comes in at standard cost,
  returned goods at a discount to it.

### on_hand.csv

`warehouse,sku,quantity`

One row per item with stock at the end of D. Ordered by `warehouse`, `sku`.

### valuation.csv

`warehouse,sku,value_cents`

Same items and order as on_hand.csv: the value of the item's lots at the
unit cost they are carried at.

### daily_cogs.csv

`date,warehouse,units_shipped,cogs_cents,shortfall_units`

One row per recent date and warehouse with at least one shipment.
`units_shipped` is the quantity asked for, `shortfall_units` the part that
was not in stock, `cogs_cents` the cost of the units taken from lots plus
the charge for the shortfall. Ordered by `date`, `warehouse`.


## Supplier statements

Every SKU is bought from one supplier, named in the `supplier` column of
`config/skus.csv`. The goods received from a supplier are billed to us once a
month on a statement.

- Each calendar month is closed a few days after it ends, once late receipts
  are in, and the statements for it are issued that day. A supplier gets a
  statement for the month when goods were received from it during the month,
  or when it has charges or fees to bill (see the later sections).
- Goods are billed at the unit cost the lot was booked at under "Receipts and
  lot cost", times the units received. A receipt belongs to the month and the
  supplier of its event date and SKU.
- A statement is due a fixed number of days after it is issued.
- The statement total is rounded to the currency step the suppliers bill in.
- Purchasing watches the largest statements of the latest statement run in a
  short ranking.

The stock reports above do not depend on anything in the supplier accounts.

### supplier_statements.csv

`month,supplier,issue_date,due_date,goods_cents,on_stop_goods_cents,late_charge_cents,reinstatement_fee_cents,rounding_cents,total_cents,paid_cents,early_discount_cents,balance_cents,settled_date`

Every statement issued on or before D, for all months so far.

- `month`: the month the statement bills.
- `issue_date`, `due_date`: when it was issued and when it is due.
- `goods_cents`: the goods received in the month.
- `rounding_cents`: what rounding the total added; negative when it took
  something off.
- `total_cents`: the statement total, all of its components put together,
  after rounding.

The other columns are described in the sections below. Ordered by `month`,
`supplier`.

### top_suppliers.csv

`rank,supplier,total_cents`

The largest statements of the most recently issued month, ranked by
statement total, `rank` 1 first. Only the header before the first
statements are issued.


## Payments to suppliers

`payments.csv` carries the payments made to suppliers.

- A payment carries no statement reference. The program allocates each
  payment to the supplier's open statements itself, in a fixed order, and
  keeps money that no statement needs as credit with the supplier.
- A statement that is paid in full soon after it is issued earns an
  early-payment discount: the discount is written off and the statement
  counts as settled.
- Credit is used up automatically on the supplier's following statements.

In supplier_statements.csv:

- `paid_cents`: money applied to the statement so far, from payments and
  from credit.
- `early_discount_cents`: the early-payment discount granted, 0 when none.
- `balance_cents`: what is still owed on the statement.
- `settled_date`: the day the statement was settled in full, empty while it
  is open.

### payment_allocations.csv

`event_date,supplier,source,statement_month,applied_cents`

One row for every amount applied to a statement, for all history up to D.
`event_date` is the day it was applied, `source` the id of the payment, or
`credit` when credit with the supplier was used, `statement_month` the
statement it went to and `applied_cents` the amount. The part of a payment
that went to no statement has a row of its own with an empty
`statement_month`. Ordered by `event_date`, `supplier`, `source`,
`statement_month`.

### payables.csv

`supplier,billed_cents,paid_cents,early_discount_cents,balance_cents,credit_cents,not_due_cents,overdue_recent_cents,overdue_aged_cents,overdue_old_cents`

One row per supplier that has at least one statement or one payment.

- `billed_cents`: the totals of all its statements.
- `paid_cents`: money applied to its statements.
- `early_discount_cents`: early-payment discounts granted.
- `balance_cents`: what is still owed over all its statements.
- `credit_cents`: money paid that is not applied to any statement.

The last four columns are described under "Overdue statements". Ordered by
`supplier`.


## Overdue statements

A statement that still has a balance after its due date is overdue.

- Overdue balances are reported by how long they have been overdue.
- Suppliers chase what we owe them in stages that follow the age of the
  oldest overdue statement. The stages are, in order of escalation, `none`,
  `reminder`, `warning`, `final_notice`.
- Very small overdue amounts are not chased.
- The ranking in top_suppliers.csv lists only suppliers we are in good
  standing with.

In payables.csv, `not_due_cents`, `overdue_recent_cents`,
`overdue_aged_cents` and `overdue_old_cents` together make up
`balance_cents`: what is not yet due, recently overdue, overdue for a while,
and long overdue.

### reminders.csv

`supplier,overdue_cents,oldest_due_date,days_overdue,stage`

One row per supplier with an overdue balance on D.

- `overdue_cents`: the balance of its overdue statements together.
- `oldest_due_date`: the due date of the oldest of them.
- `days_overdue`: the number of days from that date to D.
- `stage`: the stage reached.

Ordered by `supplier`.


## Late charges

- A statement that stays unpaid after its due date is charged a late charge
  once a grace period has passed, and again at regular intervals for as long
  as it has a balance.
- The charge is a percentage of what is still owed on that statement, with a
  minimum amount.
- The charges against one statement are capped in proportion to the size of
  that statement.
- Late charges are not paid on their own. They are put on the supplier's
  next statement, and a supplier with charges to bill but no goods received
  in the month gets a statement for the charges alone.

In supplier_statements.csv, `late_charge_cents` is the late charges billed
on the statement. They are part of `total_cents`.

### late_charges.csv

`charged_date,supplier,statement_month,days_overdue,open_balance_cents,charge_cents,billed_month`

One row per late charge, for all history up to D.

- `charged_date`: the day the charge was made.
- `statement_month`: the statement it was charged against.
- `days_overdue`: how many days that statement was overdue on that day.
- `open_balance_cents`: the balance of that statement when the charge was
  made.
- `charge_cents`: the charge.
- `billed_month`: the month of the statement that carries the charge, empty
  as long as it has not been billed.

Ordered by `charged_date`, `supplier`, `statement_month`.


## Accounts on stop

- A supplier we are far enough behind with, for long enough, puts our
  account on stop.
- An account on stop is reinstated once we have paid the overdue balance
  down far enough.
- While the account is on stop its stage in reminders.csv is `on_stop`, and
  we are not in good standing with that supplier for top_suppliers.csv.
- Each reinstatement costs a fixed fee, billed on the supplier's next
  statement. Like a late charge it is billed even when no goods were
  received in the month.

In supplier_statements.csv, `reinstatement_fee_cents` is the reinstatement
fees billed on the statement. They are part of `total_cents`.

### supplier_status.csv

`supplier,status,from_date,to_date`

The status history of every supplier that has goods received or a payment
on record, one row per period. `status` is `active` or `on_stop`.
`from_date` and `to_date` are the first and the last day of the period;
`to_date` is empty for a period that has not ended. A supplier's first
period starts on the day of its first receipt or payment. Ordered by
`supplier`, `from_date`.


## Goods received while on stop

- A supplier that has put our account on stop still delivers what was
  ordered, and the stock side books those receipts like any other. The
  supplier bills goods received while the account is on stop apart from the
  rest, with a surcharge.

In supplier_statements.csv, `goods_cents` covers the goods received on days
the account was not on stop, and `on_stop_goods_cents` the goods received on
days it was, surcharge included. Both are part of `total_cents`.
