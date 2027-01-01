# Databases page

Shows the databases ATS manages on the target server and where each of its services keeps its data. What they are, how apps connect
and how backups work is in ATS's own docs/databases.md; both ATS and the Monitor must be new enough on a server for its page to work.
On phones it is the second half of Services.

`databases_api.py` checks the input and runs one ATS operation (`databases.*`) per route, under `/api/manage/databases`, so requests
reach the target server the same way as the Services page's. Everything that takes a while runs as a job. Making a database and
making a secret do not: a job's result is kept on disk for a day, and theirs holds the new secret. The page shows it once and keeps
no copy.

## Backups through the Monitor

A plan for all services also covers every managed database; a plan for one service covers the databases it is linked to. They go to
`<remote>/<server>/databases/<database id>/`, apart from the services' own. A service with nothing left of its own to back up is
skipped, so nothing is copied twice. Copies on the server made for a plan are limited to the newest three. What is uploaded is encrypted, and the way back to a server is in docs/global-only.md, "Encrypted uploads
and recovery keys".

**Test** beside a backup loads it into a PostgreSQL of its own on the server and says how many tables and rows came back.

## Tests

`tests/test_databases_api.py`, the database cases in `tests/test_central_backups.py`, and `tests/browser_databases.py` (needs
Playwright; not run by CI).
