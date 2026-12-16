# netwatch in a container: Python (icmplib, dnspython, aiohttp), with pages in IBM's Carbon.
#   docker compose up -d --build        the service (compose.yaml)
#   docker build --target test .        its tests

# 1. Carbon's stylesheet and charts, and the IBM Plex fonts they name, served by the app
#    itself: a page opened while the line is down still draws. The faces not vendored (Serif,
#    Arabic, Hebrew, Thai, Devanagari) are taken out of the stylesheet, so nothing is asked
#    of the outside.
# Each base image by its tag and its digest: a build is the same build until the digest is moved
# on purpose (Dependabot proposes it, .github/dependabot.yml).
FROM node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS assets
WORKDIR /build
# --ignore-scripts: nothing a package ships runs at install; the files are only copied.
RUN npm install --no-audit --no-fund --omit=dev --ignore-scripts \
      @carbon/styles@1.122.0 @carbon/charts@1.27.28 @ibm/plex-sans@2.0.0 @ibm/plex-mono@2.5.0 >/dev/null \
 && mkdir -p /out/plex/sans /out/plex/mono \
 && cp node_modules/@ibm/plex-sans/fonts/split/woff2/*.woff2 /out/plex/sans/ \
 && cp node_modules/@ibm/plex-mono/fonts/split/woff2/*.woff2 /out/plex/mono/ \
 && sed -e 's#https://1.www.s81c.com/common/carbon/plex/fonts/IBM-Plex-Sans/fonts/split/woff2/#/static/vendor/plex/sans/#g' \
        -e 's#https://1.www.s81c.com/common/carbon/plex/fonts/IBM-Plex-Mono/fonts/split/woff2/#/static/vendor/plex/mono/#g' \
        node_modules/@carbon/styles/css/styles.min.css \
  | perl -pe 's/\@font-face\{[^}]*s81c\.com[^}]*\}//g' > /out/carbon.css \
 && cp node_modules/@carbon/charts/dist/styles.min.css /out/charts.css \
 && cp node_modules/@carbon/charts/dist/umd/bundle.umd.js /out/charts.js

# 2. The program.
FROM python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS base
# traceroute: where the path stops during an outage (by UDP: no privilege); tzdata: the
# local days and hours the data is filed by; sqlite3: the database at a prompt,
#   docker exec -it netwatch sqlite3 -readonly /app/db/netwatch.db
RUN apt-get update \
 && apt-get install -y --no-install-recommends traceroute tzdata sqlite3 \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY app/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY netwatch.config*.json ./
COPY app/netwatch ./netwatch
COPY app/static ./static
COPY --from=assets /out ./static/vendor
# Every text file compressed beside itself, Brotli and gzip, once and at the best level.
RUN python -m netwatch.compress static >/dev/null
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 NETWATCH_PORT=8095

FROM base AS test
COPY app/requirements-test.txt app/pytest.ini ./
RUN pip install --no-cache-dir -r requirements-test.txt
COPY app/tests ./tests
RUN python -m pytest -q tests

FROM base
# A user of its own, with no shell and no home, owning the two folders it writes and nothing else:
# the program and its pages belong to root and cannot be changed by what runs.
RUN groupadd --gid 1000 netwatch \
 && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin netwatch \
 && mkdir -p /app/data /app/db && chown 1000:1000 /app/data /app/db
USER 1000:1000
EXPOSE 8095
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8095/healthz', timeout=4).status == 200 else 1)"
CMD ["python", "-m", "netwatch"]
