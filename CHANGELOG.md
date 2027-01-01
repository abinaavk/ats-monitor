# What changed

Each version has a section here, newest first. The newest one is the version the next release gets ([docs/releases.md](docs/releases.md)).
The Monitor shows these lines in Settings > Servers > Versions.

## v1.0.0

The first numbered version. From here on the Monitor is updated to versions like this one, and no longer to whatever was merged last.

- Settings > Servers shows the version of the Monitor and of every server, what is out, and what changed in it.
- A server can go back to the version it ran before, with one button.
- `sudo python3 docker/update.py` updates the Monitor itself, and puts the old version back when the new one does not work.
- The Android app shows alerts: Settings > Alerts on this phone, right away or every 15 minutes. It needs no other app or account.
- Visits and errors of every site over time, on the Overview and in a service's Visits tab, as Cloudflare counted them. The token needs one more permission: Zone > Analytics > Read.
