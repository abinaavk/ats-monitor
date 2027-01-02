# The Monitor in Docker

The Monitor runs in containers of its own and controls every ATS from there. It is always in control mode
([global-only.md](global-only.md)): each ATS, the one on the same machine too, joins it with a one-time code.

```
browser / app            ──► tunnel ──► Monitor ◄── outbound HTTPS ── ATS on each server
GitHub, Forgejo, Gitea   ──► tunnel ──► Monitor ──► the server that runs the site
```

| Container | What it does |
| --- | --- |
| `monitor` | the pages, sign-in, the API, the connections of your servers, and the address that takes pushes |
| `control` | the background work: watching servers, alerts, handing pushes to servers and looking for missed ones, scheduled backups, load balancing |

They run without root, with a read-only file system and no capabilities. They get no Docker socket, no folder of the host and
no systemd. Their ports are open on this machine only (127.0.0.1); your tunnel is the way in. Everything they keep is in
`/data`, a Docker volume called `ats-monitor_data`.

You need Docker with Compose v2.

## A new Monitor

```sh
git clone https://github.com/abinaavk/ats-monitor /opt/ats-monitor
cd /opt/ats-monitor
cp .env.example .env                              # then set MONITOR_PUBLIC_URL in it
docker compose build
docker compose run --rm monitor password          # choose the sign-in password
docker compose up -d
```

Send the Monitor's address to `http://localhost:9998` in your tunnel. Then add servers in Settings → Servers.

## Updating

```sh
cd /opt/ats-monitor && sudo python3 docker/update.py
```

That installs the newest finished version ([releases.md](releases.md)); before the first one is out it takes the newest merged code. It builds
while the old Monitor runs, starts the new one and looks whether it works. When it does not, the version before is put back by itself. By hand
that is `sudo python3 docker/update.py --back`, and `--look` only says what is out. Settings > Servers > Versions shows the same.

A Monitor from before this has no `docker/update.py` yet: run `git pull && docker compose up -d --build` there once.

The data stays. A push that arrives while the Monitor restarts is found a few minutes later ([Pushes](#pushes)).

## Pushes

Git hosts send pushes to `https://YOUR-MONITOR/webhook`. The Monitor checks the signature against the secret of that repository,
writes the delivery down, answers, and hands it to the server that runs the site. ATS on the servers receives nothing from outside.

- **New site:** when a deploy from the Monitor is done, the Monitor connects the repository and adds the webhook, with the GitHub,
  Forgejo or Gitea account connected in Settings → Git & DNS. Where it has no access to the repository, the service's
  **Git & Webhook** tab shows the address and the secret, to add there by hand.
- **All of them at once:** Settings → Git & DNS → Pushes lists every connected repository with its last push, checks the
  webhooks, and sets the missing and outdated ones when you press the button.
- **Checks first:** a push goes live when its checks at GitHub have passed, and is held, with an alert and a **Deploy anyway** button, when one
  fails or GitHub does not run it: [deploy-checks.md](deploy-checks.md).
- **Missed pushes:** a Git host sends a push once and does not repeat it. 20 seconds after a start and every ten minutes after
  that, the Monitor asks each server for the newest commit on the branches it follows, and updates a service whose push never
  arrived. It leaves alone: services with automatic updates off, a version you rolled back, and a service that was already behind
  when the Monitor first looked at it (the page says so). It needs an ATS that has `push.heads`; an older one is named on the page.
- **The log:** Activity → Full log has every delivery, with how it ended.

Limits: only `/webhook` and `/hooks` are open without a sign-in, for pushes of at most 2 MB, 120 a minute from one address. A
delivery with a wrong signature changes nothing. If something stands in front of the Monitor (Cloudflare Access, bot protection),
let `/webhook` and `/agent/v1/` through.

**An address from before.** Webhooks made for an ATS that received pushes itself go to port 9999 on its machine. With
`MONITOR_HOOKS_PORT=9999` in `.env` the Monitor answers there too, for the webhook path only, so those webhooks and their secrets
go on working. The move below sets this by itself. To be rid of the old address, press **Set them on the repositories** on the
Pushes page, wait until the check finds every webhook right, then set the port to 0 and remove the old host from the tunnel.

## Moving from a Monitor that runs as a service

This keeps your password, trusted devices, people and what they may use, API keys and connected apps, the Monitor's log, tokens,
servers and push mappings. The old Monitor is stopped at the switch, never
changed or removed. Do it over SSH, not in the Monitor's own terminal. Nothing here stops your sites.

**0. Make a backup** of this server and copy it somewhere else: `sudo python3 docker/server.py backup`, from the clone of step 2
([below](#backing-up-and-restoring-a-whole-server)).

**1. Update ATS first**, on every server: Settings → Servers → Update, or `git pull` in its folder and restart it. From this
version on ATS brings its own copy of what the Monitor needs on a server, so removing the Monitor there later does no harm.

**2. Look, and try it beside the old one.** Clone into a new folder, not the one the running Monitor is in:

```sh
sudo git clone https://github.com/abinaavk/ats-monitor /opt/ats-monitor-docker
cd /opt/ats-monitor-docker
sudo python3 docker/move.py look --url https://monitor.example.com        # changes nothing
sudo python3 docker/move.py try  --url https://monitor.example.com        # a copy on port 9990; the old one keeps running
```

**3. Switch.** The old Monitor stops, its data is copied once more, and the new one takes over its port, so the tunnel needs no
change. If the new one does not work, the script starts the old one again by itself.

```sh
sudo python3 docker/move.py switch
```

Going back at this point is one command: `sudo python3 docker/move.py back`.

Now the ATS on this machine is out of the Monitor's reach until the next step. Your other servers work as before. Pushes still
arrive at that ATS and deploy on all servers, exactly as they did. Take your time here.

**4. The ATS on this machine joins**, and the Monitor takes over the pushes:

```sh
sudo python3 docker/move.py join
```

It first checks that this can work, asks you, and keeps a copy of `/etc/ats`. Then ATS stops for a moment, stops being the primary
Local, and joins with a code the script makes itself. The Monitor listens on the port where ATS took pushes, so the tunnel, the
webhooks on your repositories and their secrets stay as they are. Your sites keep running. If any of it fails, the script puts
everything back by itself. A push that arrives in the seconds between is found afterwards.

**5. Check.** Settings → Servers shows the server as connected. Open its services, and push a small change to one site: it shows in
Activity → Full log within seconds. In Settings → Git & DNS → Pushes, **Check webhooks** looks at every repository.

Until now everything can be undone with one command: `sudo python3 docker/move.py back`. The ATS here is then the primary Local
again and receives the pushes, and the old Monitor runs. Servers that joined the new Monitor with a code are not in the old one.

**6. Remove the old Monitor**, when you no longer want the way back: delete it in Manage like any other service. ATS sees that the
new Monitor answers on that port and keeps the address and its DNS record. Do this only while the new Monitor is running. Until
then, turn off automatic updates for it, so a push to ats-monitor does not start it again.

Your other servers keep working over the address they were paired with. Moving one to the outbound connection is optional and
needs no code: `sudo python3 app.py server join --monitor https://monitor.example.com` there, then restart its ATS.

**If you already run the separate push receiver** (`ats-webhook`): it is not needed any more. Update the Monitor and put
`MONITOR_HOOKS_PORT=9999` in its `.env`, then run `docker compose down --remove-orphans && docker compose up -d --build`. The Monitor
answers where the receiver did. The addresses and secrets stay the same.

Once the old Monitor is deleted, `back` says so and changes nothing.

## Backing up and restoring a whole server

`docker/server.py` has one short command for each step, on any server that runs ATS. It finds the folders and services itself.

```sh
cd /opt/ats-monitor-docker
sudo python3 docker/server.py look                     # what runs here; changes nothing
sudo python3 docker/server.py backup                   # one private folder in your home folder
sudo python3 docker/server.py update                   # the newest ATS; stops when its files were changed on this server
sudo python3 docker/server.py restore settings         # ATS, its settings, the tunnel and a Monitor outside Docker
sudo python3 docker/server.py restore site NAME        # one site's files
sudo python3 docker/server.py restore monitor          # the data of the Monitor in Docker
sudo python3 docker/server.py restore machine          # everything, on a new system disk with the same user, Docker and cloudflared
```

The backup holds the sites' data and files, the PostgreSQL databases of ATS, ATS with its settings and keys, the tunnel, the old
Monitor if there is one and the data of the Monitor in Docker. ATS and the Monitor stop while they are copied, your sites do not
(those on a database of ATS wait a moment). It shows how far it is, reads every file back to check it, and ends with the command that copies the folder to your
own computer. Packages (`venv`, `node_modules`) and Docker images are left out, because a deploy makes them again. A restore uses the
newest backup in your home folder, or the one you name with `--backup FOLDER`, checks it first, and moves what it replaces to a folder
in `/root`.

## What is different from a Monitor on the host

- **Terminal, Docker, services, databases, logs, AI sessions, backups:** all of a joined server, over its signed connection. The
  Monitor opens no shell on its own machine.
- **AI access:** each server keeps its own Allow, Ask and Off rules. The page shows the selected server's; requests that wait for
  you appear from every connected server.
- **Figures for the Monitor's own machine:** shown when the ATS on it has joined, as for any server.
- **Updating the Monitor:** with the command above. The Update buttons update ATS on your servers, not the Monitor.
- **rclone** for backups that go through the Monitor: `docker compose run --rm monitor rclone config`.

## Commands and backups

```sh
docker compose ps                                        # both should say healthy
docker compose logs -f
docker compose exec monitor python docker/start.py servers
docker compose exec monitor python docker/start.py join-code
```

The Monitor saves its server registry every day in the volume (`/data/registry-backups`). To put one back (it asks first
and keeps a safety copy of the registry it replaces):

```sh
docker compose exec monitor python docker/start.py backups
docker compose exec monitor python docker/start.py restore --input /data/registry-backups/FILE
docker compose restart
```

For a full private copy of everything, sign-in and tokens included:

```sh
docker compose stop
docker run --rm --user 0 --entrypoint tar -v ats-monitor_data:/data:ro ats-monitor -C /data -cz . > monitor-data.tgz && chmod 600 monitor-data.tgz
docker compose start
```

`docker compose down` keeps the data. `docker compose down -v` deletes it.

To keep the data in a folder instead of a volume, set `MONITOR_DATA=/srv/ats-monitor` in `.env` and give the folder to the
container's user: `sudo install -d -o 10001 -g 10001 -m 0700 /srv/ats-monitor`.

## On an Umbrel

An Umbrel does not need a Monitor of its own: it joins this one like any server. umbrelOS puts its own system back at every
restart, which removes an ATS installed on it, so run ATS in a virtual machine there (Machines → Debian).

The Monitor itself can run on umbrelOS 1.7 or later, because Docker's data and `/home/umbrel` are kept: clone into
`/home/umbrel`, and give it a tunnel. Two warnings, both from reading umbrelOS and not from running it there: when its own apps
fail to start, umbrelOS removes every container on the machine (the volume stays; run `docker compose up -d` again), and a
Monitor on the Umbrel is gone whenever the Umbrel is off. A virtual machine avoids the first.
