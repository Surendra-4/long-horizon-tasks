"""Everything the reports are built from, for one as-of date."""
from storeroll import accounts
from storeroll import edition
from storeroll import leases


class State(object):
    def __init__(self, feeds, facility, as_of):
        self.facility = facility
        self.as_of = as_of
        self.leases = leases.build(feeds.rentals, facility)
        self.accounts = []
        if edition.DEPTH >= 3:
            self.accounts = accounts.run(self.leases, feeds.payments, facility, as_of)
