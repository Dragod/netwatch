# netwatch

![The live page: whether the internet is up, the last 24 hours with every drop, and the speed against the plan](docs/screenshots/live.png)

![The report in the dark theme: every drop of the last days, the hours they fall in, and the message for the provider](docs/screenshots/report.png)

<sub>Made-up data: three days of a line that drops in the evening.</sub>

Watches a home's internet line all day and shows it live, with the evidence a provider asks
for when the line drops or is slow, and a message to send it. Made for a line in Italy, and set
up for any provider and plan in a few lines of settings. It runs in a Docker container:
Python, with icmplib for the pings, dnspython for DNS and aiohttp for the HTTPS probes, the
speed tests and the web server. The pages are built with IBM's Carbon design system and Carbon
Charts.

- **Live:** http://localhost:8095. Whether the internet is up, the last 24 hours as one line
  that breaks where it dropped, every speed test against the plan, every ping as it happens,
  and what happened.
- **Report:** http://localhost:8095/report. Today, 7 or 30 days, one line for each day: every
  drop with its length, the hours they fall in, speed against the plan, and a message to copy
  and send the provider, in Italian or English. "Save as PDF" prints it in the light theme,
  ready to attach to a complaint; for a line in Italy, beside the message, a pointer to AGCOM's
  MisuraInternet (below).

Why they look as they do is in `docs\design.md`.

Both pages are in English and Italian and have a light and a dark theme. The switches are in
the settings at the right of the header: the language, and Auto, Light or Dark (Auto follows
the system). This browser remembers the choice. The words are in `app\static\i18n.js`, and a
test fails if a word is missing in either language.

**Alerts:** in the same settings, Alerts → On, then allow the browser's prompt. A system
notification comes when the internet drops, when it is back, and when the provider gives the line
a new public IP. Only while a Live tab is open somewhere in the browser; no alert can reach a phone
during a drop, since there is no internet to send it over.

## Let an AI assistant set it up

Never used Docker? An AI assistant that can run commands on your computer (Claude Code, Codex,
Cursor, or the desktop app of Claude or ChatGPT) can do the whole setup with you. Paste it this:

> Set up netwatch on my computer for me: https://github.com/Dragod/netwatch. Follow the guide
> for AI assistants in its AGENTS.md, ask me what you need, and explain each step simply.

It asks for your provider and your plan's speeds, finds the rest itself, installs Docker if you
agree, and opens the page when it is done. The guide it follows is `AGENTS.md`: it tells the
assistant never to ask for a password, never to open netwatch to the internet and never to
delete your measurements.

## Running it

1. Copy `netwatch.config.example.json` to `netwatch.config.json` and make it yours (the
   settings, below). Without it, netwatch runs with the example.
2. Optionally, copy `.env.example` to `.env`: the port, who may open the pages, the clock.
3. From this folder: `docker compose up -d --build`.

The pages are at http://localhost:8095. The container restarts by itself (`restart:
unless-stopped`) and starts with Docker Desktop. To stop it: `docker compose down`. A setting
that cannot work stops it at once with one line that names the key (`docker compose logs`).

`netwatch.config.json` and `.env` are ignored by git: your addresses never reach a repository.

## The settings

`netwatch.config.json` holds only what is yours; everything else takes the defaults written at
the top of `app\netwatch\config.py`, which say what each key does. After a change, run
`docker compose up -d --build` again.

| Key | What it is | Example |
| --- | --- | --- |
| `isp.name` | The provider, named on both pages and in the message | `"TIM"`, `"Fastweb"` |
| `isp.country` | `"IT"` adds AGCOM's MisuraInternet beside the message | `"IT"` |
| `isp.connection` | `"pppoe"` (most FTTH and FTTC in Italy) or `"other"`: how the message speaks of a new public IP | `"pppoe"` |
| `isp.letterLanguage` | The message's language, `"it"` or `"en"` | `"it"` |
| `isp.bras` | Optional: the BRAS the router's log names at each drop, for the message | `""` |
| `plan.name`, `plan.downMbps`, `plan.upMbps` | What the contract promises | `"FTTH 1 Gbit"`, `1000`, `300` |
| `router.address` | The router: pinged every second, so a drop is told apart from the home network | `"192.168.1.1"` |
| `router.name`, `router.model` | How the pages name it; its model, for the message (optional) | `"Router"`, `""` |
| `dnsServer` | A DNS server of your own (Pi-hole, AdGuard Home...), or `null` | `{"name": "Pi-hole", "address": "192.168.1.2"}` |
| `speed.everyMin` | Minutes between speed tests; `0` turns them off (a metered line) | `60` |
| `speed.servers` | The servers the tests use, in order: the next one takes over when one refuses | Cloudflare, Clouvider, Hetzner |
| `publicIp.everySec` | Seconds between checks of the public IP; `0` turns them off | `30` |
| `keepDays` | Days of measurements kept | `90` |
| `internetTargets` | What is pinged on the internet: an outage is all of them silent | Cloudflare, Google, Quad9 |
| `http.urls` | Sites timed every minute | Cloudflare, Google |

Any other key of the defaults (the speed test's sizes, the timeouts, the DNS name asked) can be
written the same way, and replaces only itself. A list (`speed.servers`, `internetTargets`)
replaces the whole list. A speed server is written like this:

```json
{"id": "clouvider", "name": "Clouvider (Frankfurt)",
 "down": "https://fra.speedtest.clouvider.net/backend/garbage.php?ckSize={mb}",
 "up": "https://fra.speedtest.clouvider.net/backend/empty.php", "upChunkBytes": 4000000}
```

`down` is the download's address: `{bytes}` or `{mb}` in it say the size, and an address with
neither is a large file, of which only the first bytes are asked for. `up` is where uploads go,
or `null` for a server that only serves downloads. `upChunkBytes` is the most the server takes
in one upload; netwatch sends several when it takes less than a test sends. `maxStreams` is
how many transfers at once it allows one line: a server that allows fewer than a part needs is
not asked for that part (Hetzner allows two, so it only does the download alone). Any
[LibreSpeed](https://librespeed.org) server works with the `garbage.php` and `empty.php` of
its backend; one near home measures the line best.

In `.env`: `TZ` (the clock the days and hours go by, `Europe/Rome` unless said),
`NETWATCH_PORT` (`8095`), `NETWATCH_BIND` (`127.0.0.1`, this computer alone; `0.0.0.0` lets
a phone of the home open the pages) and `NETWATCH_HOSTS` (names besides localhost and IP
addresses the pages answer to, such as `netwatch.lan`).

## What it measures

- **Ping, every second:** the router (and any other machine of the home's listed as `lan`),
  and 1.1.1.1, 8.8.8.8 and 9.9.9.9.
  - An **outage** is every internet target silent for 4 seconds or more.
  - If the router still answers, the outage is the line's ("line"). If not, it is the home
    network's ("local").
  - During each outage a traceroute records where the path stops.
  - When nothing was measured, the pages say why: netwatch was restarting or was off, or the
    computer was asleep. A restart takes a few seconds and says nothing of the line.
- **TCP connection, every 10 s:** to the three internet targets.
- **DNS, every 30 s:** the same question asked of each server listed (the example: the router,
  Cloudflare and Google).
- **HTTPS, every minute:** the addresses listed, timed step by step.
- **Speed test, every hour unless set:** one download alone, four downloads at once and four
  uploads at once, to Cloudflare's speed test unless it refuses. Each test moves about 165 MB:
  some 4 GB a day every hour, 8 GB every 30 minutes, 16 GB every 15. For about ten seconds a
  test takes the whole line, which a video call or a game may notice.
  - Cloudflare limits how much one line downloads, and the more often a line tests, the sooner
    it is refused: at every 15 minutes it can refuse for hours. Ask for a test every 30 minutes
    or more.
  - A server that refuses (HTTP 429, or any answer that is not the bytes) says how long to
    wait, and netwatch leaves it alone that long, an hour when it does not say, a restart
    included (the `speed-rest` event). Meanwhile that part of the test, and the next tests, go
    to the next server of `speed.servers` able to do it: Clouvider's public LibreSpeed server
    in Frankfurt (downloads and uploads), then Hetzner's in Falkenstein (the download alone).
  - A server that cannot be reached is no reason to try another: that is the line, and it is
    what is measured.
  - Servers in other places give other numbers, so both pages say which server measured each
    test, and the live page says which server is waiting and until when.
  - A restart never adds a test: the first one after it waits for the interval since the last.
- **Public IP, every 30 s:** read from `https://1.1.1.1/cdn-cgi/trace`. Most Italian lines (PPPoE)
  get a new address each time the provider opens a new session, so a new one proves the line
  dropped, even when the drop was too short to lose a ping. The changes are on both pages and
  in the message to the provider (`ip` events).

From inside Docker Desktop, the router answers a few ms slower than from the computer itself.
That is Docker's network, not the Wi-Fi.

## Security

- **Who can open the pages:** this computer alone, unless `NETWATCH_BIND=0.0.0.0`. The pages
  ask for no password, so then anyone on the home's network can read them: the public IP,
  the router's address, when the line dropped. Never forward the port on the router.
- **Which addresses they answer to:** localhost, an IP address, or a name of `NETWATCH_HOSTS`.
  Any other name is refused (421), so that a web page cannot point a name of its own at this
  computer and read the pages from the browser (DNS rebinding). Every page is sent with a
  strict Content-Security-Policy: no script but its own, no frame, no form.
- **The container** runs as a user of its own (uid 1000) with every capability dropped and
  `no-new-privileges`; its filesystem is read-only but for the two folders it writes and a
  small `/tmp` that cannot run anything; it is held to 1 GB of memory, one processor, 128
  processes and 4096 open files. Pinging needs no privilege: the sysctl in `compose.yaml` opens
  the unprivileged ICMP socket to the container's own group alone.
- **The image** is built from base images pinned by digest, Python packages pinned by
  version, and npm packages installed without running their scripts. Dependabot
  (`.github/dependabot.yml`) proposes the updates.
- **What it sends out:** pings and connections to the addresses of the settings, DNS questions,
  HTTPS to the sites listed, the speed tests to the servers of `speed.servers` (Cloudflare,
  and Clouvider or Hetzner only when it refuses), and the public IP read from Cloudflare. Nothing else, and no data about the home leaves the computer.

## The data

Everything is in one SQLite database, `netwatch.db`: a table per kind of measurement (`ping`,
`tcp`, `dns`, `http`, `speed`, `system`) and `events` for outages, traceroutes and gaps. Every
row has `ts`, in milliseconds since 1970 (UTC). A ping that got no answer has `rtt_ms` NULL.

- The live database is in the Docker volume `netwatch_netwatch-db`, not in this folder. SQLite
  is not safe on a folder Docker Desktop shares from Windows.
- Once a day the monitor writes a whole copy to `data\netwatch.db`, which you can open with any
  SQLite tool (DB Browser for SQLite, `sqlite3`, Python). The first copy is a minute after
  the container starts.
- Rows older than `keepDays` (90) are deleted, also once a day.
- The report's numbers go to `data\report-7.json` and `data\summary.json`.

The CSV day folders the earlier versions wrote (`data\YYYY-MM-DD\`) were read into the database
once. The `imported` table lists them, and they are never read again. They can be deleted.

To query the live database, open a SQLite prompt in the container (`-readonly`, so a query
never changes anything):

```
docker exec -it netwatch sqlite3 -readonly -box /app/db/netwatch.db
```

For example, lost pings per target in the last hour:

```
select target, count(*) pings, sum(rtt_ms is null) lost, round(avg(rtt_ms), 1) avg_ms
  from ping where ts > (unixepoch() - 3600) * 1000 group by target;
```

`datetime(ts / 1000, 'unixepoch', 'localtime')` turns a `ts` into Italian time. `.tables` lists
the tables and `.quit` leaves.

How fast it grows: about 18,000 rows an hour (5 pings a second), about 20 MB a day. The 90
days it keeps come to about 1.8 GB, and the copy in `data\` to as much again.

## MisuraInternet (Italy)

AGCOM's own speed test (https://www.misurainternet.it/), free, with SPID. Its certificate is
what an Italian provider has to answer to: below the plan's guaranteed speed, it lets you complain and, if
nothing changes, leave without a penalty. Its program, Ne.Me.Sys, has to run on a computer
wired to the router by Ethernet with Wi-Fi off, over two sessions some 45 days apart.
netwatch's numbers are evidence, not a certificate.

## The code

- `app\netwatch\`: the program.
  - `monitor.py` runs the probes.
  - `db.py` is the database: written by a thread that commits once a second.
  - `live.py` is the live stream.
  - `aggregate.py` counts the report's numbers.
  - `web.py` is the server.
- `app\static\`: the two pages. `common.js` is what both use, `figures.js` draws the lines,
  `i18n.js` holds every word.
- `app\tests\`: the tests. Run them with `docker build --target test .`.

## License

MIT: see `LICENSE`.
