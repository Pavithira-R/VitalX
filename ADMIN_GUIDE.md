# ADMIN GUIDE

Hospital administrators manage users, roles, staff, wards, beds, reports, audit and system health.

Critical bed rules are database-backed: an occupied bed has one current patient, admission/transfer operations are transactional, discharge moves the bed to cleaning, and cleaning returns it to available/vacant state.

Development demo reset is destructive. Use a backup before any reset in a shared environment.
