# Dogear

A self-hosted reading-progress sync server with a web dashboard. It's compatible with the **Progress sync** plugin in [KOReader](https://koreader.rocks/).

Dogear is an independent project and isn't affiliated with KOReader.

It speaks the same protocol as the official [koreader-sync-server](https://github.com/koreader/koreader-sync-server): the same routes, status codes, error codes and JSON bodies. KOReader treats it as a normal custom sync server, so the plugin needs no changes.

## What you get beyond the official server

| | Official server | Dogear |
|---|---|---|
| Progress sync (register, auth, push, pull) | ✓ | ✓ |
| Change password, delete account endpoints | ✓ | ✓ |
| Storage | Redis | SQLite file (default) or PostgreSQL |
| Stored credentials | KOReader key kept as-is | Key salted and hashed (PBKDF2-SHA256) |
| Web dashboard of your library | | ✓ |
| Titles and authors (when KOReader sends book metadata) | | ✓ |
| Rename books that have no metadata | | ✓ |
| Reading history per book (sessions, device, % gained) | | ✓ |
| Stats: yearly heatmap, 30-day chart, streak, finished this year | | ✓ |
| Mark finished / unfinished, remove a book | | ✓ |
| JSON export of all your data | | ✓ |
| Admin tab: users, open/close registration | | ✓ |
| CLI for account recovery | | ✓ |

## Run it

### Docker (recommended)

```bash
docker compose up -d
# dashboard + sync endpoint at http://<your-host>:8080
```

All data lives in `./data` (the SQLite database and a generated session secret). Back up that folder.

**HTTPS:** for access over the internet, put your domain in `Caddyfile` and start with `docker compose --profile https up -d`. Caddy gets a certificate automatically. Then set `SECURE_COOKIES: "true"`. On a home network only, or through Tailscale/WireGuard, plain HTTP is fine.

### Without Docker

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

## Connect KOReader

1. Open any book, then **Tools (🔧) → Progress sync → Custom sync server** and enter your server URL, e.g. `https://sync.example.com` or `http://192.168.1.20:8080`.
2. Choose **Register** (first time) or **Login**.
3. In the same menu, turn on the option to send book metadata (recent KOReader versions) if you want titles and authors on the dashboard. Without it, the server only sees a hash of each file and you can name books yourself.
4. Do the same on every device, with the same account. Use the same **document matching method** (binary or filename) on all of them, or the devices won't recognize each other's books.

Sign in to the dashboard at the same URL with the same username and password.

The **first account created becomes admin**. After you've registered everyone who needs an account, close registration in the **Admin** tab (or set `OPEN_REGISTRATION=false`).

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `./data` (`/data` in Docker) | Where the SQLite DB and secret key live |
| `DATABASE_URL` | `sqlite:///$DATA_DIR/dogear.db` | Any SQLAlchemy URL, e.g. `postgresql+psycopg://user:pw@host/db` |
| `OPEN_REGISTRATION` | `true` | Starting value for sign-ups; the Admin toggle overrides it |
| `SECRET_KEY` | generated, saved in `DATA_DIR` | Signs dashboard session cookies |
| `SECURE_COOKIES` | `false` | Set `true` when served over HTTPS |
| `HISTORY_COALESCE_SECONDS` | `300` | Pushes from one device less than this far apart are merged into one reading session |
| `FINISHED_THRESHOLD` | `0.99` | Progress at which a book is marked finished automatically |

## Admin CLI

```bash
docker compose exec dogear python -m app.cli list-users
docker compose exec dogear python -m app.cli create-user alice --admin
docker compose exec dogear python -m app.cli set-password alice   # account recovery
docker compose exec dogear python -m app.cli make-admin alice
docker compose exec dogear python -m app.cli registration off
```

## Notes

- **Passwords.** KOReader never sends your real password. It sends `md5(password)` as a "key", and that key is what logs you in. The dashboard takes your normal password and derives the same key. The server stores only a salted, stretched hash of the key.
- **Changing your password** (in the dashboard or from KOReader) signs out every dashboard session. Each KOReader device then needs to log in again.
- **Removing a book** deletes only the server's copy of its position and history. Your devices keep their own.
- **Statistics** come from sync pushes, so they're only as detailed as your sync settings. KOReader's option to sync periodically every few pages gives finer sessions.
- **API docs** are at `/api/docs`.

## Development

```bash
pip install -r requirements-dev.txt
pytest          # protocol tests that act like the KOReader client, plus dashboard API tests
```

Layout: `app/kosync.py` (the KOReader protocol), `app/web.py` (dashboard API), `app/static/` (dashboard, plain HTML/JS with no build step), `app/db.py` (models), `app/cli.py`.

## License

MIT. See [LICENSE](LICENSE).
