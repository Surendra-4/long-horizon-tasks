"""The report modules: FILENAME, header() and build(state) -> rows in output order."""
from storeroll import edition
from storeroll.reports import collections_report
from storeroll.reports import late_fees
from storeroll.reports import occupancy
from storeroll.reports import overlock_status
from storeroll.reports import payment_allocations
from storeroll.reports import rent_roll
from storeroll.reports import tenant_balances
from storeroll.reports import tenant_statements
from storeroll.reports import top_tenants

BY_STAGE = (
    (1, occupancy),
    (2, rent_roll),
    (3, tenant_statements),
    (3, top_tenants),
    (4, payment_allocations),
    (4, tenant_balances),
    (5, collections_report),
    (6, late_fees),
    (7, overlock_status),
)


def active():
    return [module for stage, module in BY_STAGE if edition.DEPTH >= stage]
