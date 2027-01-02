# What changed

Each version has a section here, newest first. The newest one is the version the next release gets ([docs/releases.md](docs/releases.md)).
The Monitor shows these lines in Settings > Servers > Versions.

## v1.0.0

The first numbered version. From here on the Monitor is updated to versions like this one, and no longer to whatever was merged last.

- The menus go from what is used every day to what is set up once, on a phone and a computer. Settings has pages of its own for alerts and for backups, and **More** (or / on a computer) finds any page, setting or service.
- Settings > Servers shows the version of the Monitor and of every server, what is out, and what changed in it.
- A server can go back to the version it ran before, with one button.
- `sudo python3 docker/update.py` updates the Monitor itself, and puts the old version back when the new one does not work.
- The Android app shows alerts: Settings > Alerts on this phone, right away or every 15 minutes. It needs no other app or account.
- In the Android app, logs and recovery keys are saved as files: the phone asks where.
- Visits and errors of every site over time, on the Overview and in a service's Visits tab, as Cloudflare counted them. The token needs one more permission: Zone > Analytics > Read.
- Databases > Rewind: a database goes back to any minute of the last days.
- Docker > Images: how full the disk is, and clearing what old builds left.
- "Look at its tables" on a database shows its rows, read-only. Administrators have it, and accounts get it with the permission "Look at the rows in its database". API keys, connected apps and AI sessions never do.
- An alert when a site is up but its pages fail, with the pages that fail, and one when they work again. Settings > Alerts has a switch and how strict it is.
- Settings > This server > Linux updates shows what waits on each server and installs it, security updates on their own, after saying what restarts. An alert comes when security updates have waited for three days.
- Live copies take Docker Compose apps, and show from when the last whole copy is.
- Services > App store installs ready-made apps such as Jellyfin, Navidrome, Vaultwarden and Uptime Kuma: a name, an address, and it runs.
- A service's Sign-in tab makes the site private: the people you name sign in, everyone else stays out. Webhooks and apps keep the addresses you leave open.
- Settings > This server has the switch for the "Back soon" page that visitors see while a site is down.
