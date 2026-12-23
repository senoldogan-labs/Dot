"""SQL shared by reads of working runs and their schedules."""

from dotagent.store.models import WORKING_STATUSES

# The working states of a run, as SQL: the ones a run may end from (item 1045), ``ending`` among them.
_WORKING_SQL: str = ", ".join(f"'{status}'" for status in sorted(WORKING_STATUSES))
