# Bee Hive Tracker

A mobile-first, self-hosted hive inspection log built with FastAPI, SQLite, Pillow, and a small dependency-free JavaScript frontend. This stack keeps deployment modest while providing typed HTTP routing, transactional storage, safe multipart uploads, and server-side photo orientation/resizing.

## Start locally

Requires Python 3.11+.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn beekeeper.app:app --reload --port 8888
```

Open `http://localhost:8888`. Data defaults to `./data`; change it with `BEEKEEPER_DATA_DIR`. LAN HTTP is suitable only for development and Safari will not enable the service worker there. For an iPhone/iPad Home Screen installation, terminate HTTPS with Caddy, nginx, or another trusted reverse proxy and set `BEEKEEPER_HTTPS_ONLY=true`.

### Run automatically with systemd

The included user service runs the app on port 8888, restarts it after failures, and stores persistent data under `./data`:

```bash
mkdir -p ~/.config/systemd/user
systemctl --user link "$PWD/deploy/beekeeper.service"
systemctl --user daemon-reload
systemctl --user enable --now beekeeper.service
sudo loginctl enable-linger "$USER"
```

Login lingering is required for a user service to start during boot without waiting for an interactive login. Check it with `loginctl show-user "$USER" -p Linger`. Useful operating commands are:

```bash
systemctl --user status beekeeper.service
journalctl --user -u beekeeper.service -f
systemctl --user restart beekeeper.service
```

## Security boundary

This release deliberately targets one user or a trusted household on a private network. It has no accounts. Do not expose it directly to the public internet. For remote access, put it behind an authenticated HTTPS gateway (for example Tailscale, Authelia, or an identity-aware reverse proxy). The server uses same-origin APIs, no wildcard CORS, restrictive browser security headers, bounded bodies/photos, generated storage names, and privacy-safe request logs.

## Data, migration, backup, and export

Startup creates versioned normalized tables under `data/beehive.db` and photo variants under `data/photos/`. Before placing an old database here, keep its original copy and run:

```bash
python3 -m beekeeper.cli --data-dir ./data migrate-dry-run
python3 -m beekeeper.cli --data-dir ./data backup ./backups
```

The dry run reports legacy schema status plus missing/orphan photo files without deleting anything. This empty source checkout contained no old app/database, so automatic destructive reshaping of an unknown historical schema is intentionally not performed. The normalized target and compatibility report are tested; a real legacy fixture is required before adding a specific in-place converter. Never replace the only legacy copy.

Create a human-readable JSON/CSV export with:

```bash
python3 -m beekeeper.cli --data-dir ./data export ./export
```

Restore while the service is stopped by replacing `beehive.db` and its matching photos directory from one backup timestamp. Backups use SQLite's online backup API, so WAL state is safely included.

The cog menu in the app downloads a complete ZIP containing a consistent SQLite snapshot and every inspection photo variant. Restore validates the SQLite integrity, Beekeeper schema, ZIP layout, and required photo files before replacing the live database and photo directory together. Older database-only `.db` and `.zip` snapshots remain accepted; restoring one preserves the current photo directory.

## Production example

`docker compose up -d --build` binds the app only to localhost. Proxy HTTPS to `127.0.0.1:8888`, preserve the host/protocol headers, mount `./data` on durable storage, and schedule the backup command to separate storage. Graceful `SIGTERM` shutdown is handled by Uvicorn; SQLite WAL and foreign keys are enabled at every connection.

## Limits and behavior

- Hive names: 100 characters; notes: 10,000 characters.
- Photos: 10 per inspection, 15 MB per upload, 80 megapixels; JPEG, PNG, WebP, and iPhone HEIC/HEIF are decoded server-side. Orientation metadata is applied before JPEG display and thumbnail variants are generated.
- Drafts autosave in local storage and remain through reload/offline errors. Saves are not falsely queued; reconnect and retry. New inspection creation is idempotent.
- The PWA shell works offline and navigation is network-first. Previously loaded API content is not presented as fully available offline.
- Stable routes support reload and browser history. Dates are constructed in the device's local timezone.

Target: current and previous major Safari/iOS/iPadOS versions at deployment time. Physical-device acceptance (camera/library, VoiceOver, standalone/safe-area behavior, keyboard, split view, and large portrait photos) remains required because it cannot be certified in a container.

## Checks

```bash
ruff check beekeeper tests
pytest
python3 -m beekeeper.cli --data-dir /tmp/beekeeper-check migrate-dry-run
```

The API suite covers the end-to-end data journey, idempotency, archive/restore, photos, validation, and missing ownership. The frontend intentionally avoids HTML injection APIs and inline handlers; all user content is assigned as text. Browser automation is not bundled to avoid a Node/browser runtime dependency, so automated WebKit and accessibility scanning should be added to CI where Playwright browsers are available.
