# Trusted SQL routine namespaces

Migration 146 pins the search path of 53 reviewed operator, authentication,
rights/claim and notification routines, including helper functions called by
privileged definer routines. The order is PostgreSQL's catalog, the exact
trusted migration schema, then temporary objects last.

The function bodies, owners, grants, RLS, proof checks and persistence
contracts are unchanged. No extra role permissions or account actions are
introduced. The migration fails if a reviewed routine is missing or has
unanticipated overloads. Production runtime must still lack CREATE on the
trusted application schema and use the separately verified privilege profile.

The disposable database check uses a synthetic temporary relation to verify
the real retirement state is unchanged, and inspects the routine configuration
of all 53 names. Actual PostgreSQL CI is required before rollout. This does
not certify all older SQL or protect a compromised trusted migration owner.

Reference: [PostgreSQL CREATE FUNCTION, safe definer guidance](https://www.postgresql.org/docs/16/sql-createfunction.html).
