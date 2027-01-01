# Visits and errors

How many visits, requests and errors each site had, by the hour, day or week: on the Overview for all sites, and in the **Visits** tab of a
service with both charts and a table. Each time range (24 hours, 7 days, 30 days, 12 months) works on a phone too.

## Where the numbers come from

Every site is reached through Cloudflare, which counts what passes anyway. The Monitor asks Cloudflare for those counts every ten minutes, one
question for each domain, with the token it already has (Settings > Git, DNS & backups). The token needs one more permission:

1. At Cloudflare, open **My Profile > API Tokens** and edit the token of this Monitor.
2. Add **Zone > Analytics > Read** for your domains, and save. The token itself stays the same.
3. Press **Look again** on the Overview.

The first look goes back up to 30 days, as far as Cloudflare remembers on your plan.

Nothing is put in front of the sites and nothing runs on the servers, so the numbers cost them nothing.

## What they mean

| Number | What it is |
| --- | --- |
| **Visits** | Someone who comes from another site or types the address, as [Cloudflare defines it](https://developers.cloudflare.com/analytics/account-and-zone-analytics/zone-analytics/). |
| **Requests** | Everything a browser asked for: pages, pictures, scripts. |
| **Errors** | Answers of 500 and up: the site failed, or Cloudflare could not reach it. |
| **Refused** | Answers from 400 to 499: a page that does not exist, a sign-in that is needed, something Cloudflare blocked. |

What they cannot tell:

- how many different people came. Someone who returns is a new visit, and search engines and bots are in the numbers;
- visits that do not go through Cloudflare, such as at home by the server's own address;
- exact figures on a busy site, where Cloudflare estimates from a sample;
- anything about a site whose domain is not at Cloudflare or not covered by the token. The tab says so.

An alert when a site's pages start to fail comes from the same counts: [error-alerts.md](error-alerts.md).

## What is kept

Sums only, in `visits.sqlite3` beside the registry: for each site and hour for 35 days, for each site and day for 13 months. No name, address,
country, browser or page of a visitor is asked for or stored. While a site fails, the addresses of its three worst pages are asked for and kept until it works again. The file is not in the registry's backup; after a loss Cloudflare fills the
last 30 days in again.

Days start at midnight where you are. Sums are kept by the hour, so in a half-hour zone such as India a day starts at half past twelve.
Weeks in the 12 months start at midnight UTC.

## Who sees it

Administrators see every site. Anyone else sees the sites they may look at ([accounts.md](accounts.md)).

`visits.py`: `find_sites` (hourly, which sites there are), `read` (a round), `series` (the bars). `GET /api/visits?range=week&offset=19800`,
`GET /api/visits/<server>/<service>`, `POST /api/visits/check`. Cloudflare's limits are asked for and kept to (`limits`); an answer that would
be too long is asked for in halves. `tests/test_visits.py`.
