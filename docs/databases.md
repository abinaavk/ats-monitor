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

## Rewind

**Turn on** beside "Rewind to any minute" makes ATS keep every change of the databases on that server, for as many days and in as much space as you choose. Then **Rewind to a minute** in a database's panel
brings it back as it was at a moment: as a new database beside the current one, or in its place after a backup. The moment is in the time zone of whoever looks at the page. How it works is in ATS's docs/rewind.md.

Turning it on, changing it or off is for administrators. Putting a database back in place needs "Delete", like a restore; making a new one from it needs "See passwords" for that database and "Make new ones". No API
key, connected app or AI session can rewind a database.

## Looking at the rows

**Look at its tables** (on a database, and on a service with SQLite files) shows the tables, a page of 50 rows at a time, with sorting, one search, and a whole row when you press it. Nothing can be changed there.
It is for administrators, and for accounts that were given "Look at the rows in its database" (`data`) for that database or service. No API key, connected app or AI session has it, whoever it belongs to.
The log on the server and the Monitor's activity say who looked at what. The routes are `POST /api/manage/tables/list` and `/rows` (`tables_api.py`); how ATS reads is in its docs/tables.md.

## Tests

`tests/test_databases_api.py`, the database cases in `tests/test_central_backups.py`, and `tests/browser_databases.py` and `tests/browser_tables.py` (need
Playwright; not run by CI).
