# Feed contract

What the warehouse system and the accounts payable export promise. The
reports depend on every point below.

## Files

Each delivery is a directory named after its date (UTC, `YYYY-MM-DD`) with
four CSV files, each with a header line:

| file | columns |
|---|---|
| `receipts.csv` | `id,version,event_date,cancelled,warehouse,sku,qty,unit_cost_cents` |
| `shipments.csv` | `id,version,event_date,cancelled,warehouse,sku,qty` |
| `adjustments.csv` | `id,version,event_date,cancelled,warehouse,sku,qty_delta,reason` |
| `payments.csv` | `id,version,event_date,cancelled,supplier,amount_cents` |

`event_date` is the day the movement happened in the warehouse. `warehouse`
and `sku` always name an entry in `config/`. `qty` is a positive whole
number of units. `unit_cost_cents` is the purchase price per unit, a positive
whole number. `qty_delta` is a whole number, never zero: positive when stock
is added to the books, negative when it is taken off. `reason` is one of
`COUNT`, `DAMAGE`, `RETURN`, `SCRAP`.

In `payments.csv`, `event_date` is the day a payment to a supplier was made,
`supplier` is a supplier named in the `supplier` column of `config/skus.csv`
and `amount_cents` is the amount paid, a positive whole number.

## Rules

1. Deliveries. There is one delivery per calendar date. Dates are
   consecutive, none is skipped. Every delivery has all four files. A file
   with no rows for that day is still there and holds only its header line.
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
   or `event_date`. Every other column can change, including the warehouse,
   the SKU, the supplier, the reason and the sign of `qty_delta`. `cancelled` is 0 or 1 and
   is versioned like any other column: a record whose highest version has
   `cancelled=1` counts in no report, and a higher version can set it back
   to 0.
5. Repeated rows. The same row (same `id` and `version`) can be delivered
   any number of times, in one file or across deliveries. It is identical
   every time and counts once.
6. Order does not matter. Which delivery a row came in, and where it sits in
   its file, has no effect on any report.
7. As-of date. A run for date D uses the deliveries dated D or earlier and
   nothing else. It can be made for any date that has a delivery; deliveries
   dated after D may be present and are ignored.

## Value ranges

Every delivery history stays inside these limits:

- at most 400 consecutive delivery dates, all between 2026-01-01 and
  2029-12-31;
- `id` is 16 lowercase hexadecimal characters, `version` is 1 to 999;
- `warehouse` and `sku` can be any warehouse and any SKU in `config/`, in any
  combination, whether or not that SKU was ever received there;
- `qty` is 1 to 20000 in `receipts.csv` and 1 to 1000 in `shipments.csv`;
  `qty_delta` is -20000 to 20000 and never 0; `unit_cost_cents` is 1 to
  1000000; `amount_cents` is 1 to 2000000000;
- for one warehouse, SKU and event date there are at most 10 receipts, 40
  shipments and 10 adjustments; for one supplier and event date at most 10
  payments;
- a delivery has at most 1000 rows per file.
