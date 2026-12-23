"""The report modules: FILENAME, header() and build(book, as_of) -> rows in output order."""
from stockrep import edition
from stockrep.reports import daily_cogs
from stockrep.reports import late_charges
from stockrep.reports import lot_ledger
from stockrep.reports import on_hand
from stockrep.reports import payables
from stockrep.reports import payment_allocations
from stockrep.reports import reminders
from stockrep.reports import supplier_statements
from stockrep.reports import supplier_status
from stockrep.reports import top_suppliers
from stockrep.reports import valuation

BY_STAGE = (
    (1, lot_ledger),
    (2, on_hand),
    (2, valuation),
    (2, daily_cogs),
    (3, supplier_statements),
    (3, top_suppliers),
    (4, payment_allocations),
    (4, payables),
    (5, reminders),
    (6, late_charges),
    (7, supplier_status),
)


def active():
    return [module for stage, module in BY_STAGE if edition.DEPTH >= stage]
