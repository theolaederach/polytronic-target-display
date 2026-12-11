# Agent Guide

## Project shape

- `main.py` is the launcher. It loads `.env`, starts the TCP listener in a daemon thread, and starts the Flask server. It also supports `--listener_only` to run just the TCP listener.
- `listener.py` parses semicolon-delimited target packets, filters connections by `ALLOWED_IPS_LISTENER`, and dispatches them to `database.writer.InitTarget`.
- `server/app.py` creates the Flask app, binds CSRF / rate-limiter extensions, starts the background weather updater, and registers the API and HTML route blueprints.
- `server/extensions.py` instantiates `CSRFProtect` and `Limiter` so blueprints can import them without circular imports.
- `server/api/__init__.py` registers two nested blueprints:
  - `api_shots` (from `server/api/shots.py`) under `/api/shots`
  - `api_shooters` (from `server/api/shooter.py`) under `/api/shooters`
- `server/api/shots.py` exposes `GET /api/shots/targets?target=N` (public target number is 1-based, converted to zero-based internally) and `GET /api/shots/targets/all`.
- `server/api/shooter.py` exposes `GET /api/shooters/name/all` (returns all shooter numbers and all dates).
- `server/routes/` is a package that aggregates three blueprints:
  - `default_routes.py` : home, target display (`/target`, `/target/fullscreen`), credits, login page
  - `statistics.py` : shooter statistics (`/statistics/<id>/<date>`) and programme detail (`/statistics/programm/<id>`)
  - `admin.py` : group / society management, shooter assignment, login/logout
- `server/weather.py` fetches OpenWeather data in a background thread and writes it to `weather.json`, read by the home page.
- `database/connection.py`, `reader.py`, and `writer.py` contain MariaDB access and current-target state. The schema is `database/src/create_structure.sql`.
- `create_admin.py` is a CLI utility (`python create_admin.py <username>`) that creates an admin user with a hashed password.

## Setup and commands

Use Python 3.11+ and install dependencies with `pip install -r requirements.txt`. On Windows, activate `.venv\\Scripts\\activate` first.

- Run the application: `python main.py`
- Run without starting the TCP accept loop: `python main.py --web_server_only`
- Run the TCP listener only: `python main.py --listener_only`
- Check Python syntax without connecting to MariaDB: `python -m compileall main.py listener.py server database`

The application still imports `listener.py` in web-only mode, and that module initializes target state through the database layer. A working `.env` and reachable MariaDB database are therefore required for normal startup. Required settings are documented in `.env.example` and [README.md](README.md).

There is currently no automated test suite. For route or frontend changes, use the running Flask app and verify the affected URL and browser polling behavior.

## Change guidance

- Preserve the packet field positions and target numbering conventions in `listener.py` and `server/api/shots.py`; changes can silently corrupt target routing or shot data.
- Keep SQL parameterized through the existing database helpers. Do not put credentials in source files or commit `.env`.
- Keep Flask route/template relationships consistent: templates use `url_for('static', filename=...)` for assets.
- Preserve the existing Python and vanilla JavaScript style unless a change requires a broader refactor. Keep public function names and API response fields stable.
- Make database schema changes in `database/src/create_structure.sql` and update related reader/writer code together.
- The admin area relies on Flask sessions (signed by `SECRET_KEY`) plus CSRF tokens and rate-limiting. When modifying forms or auth logic, ensure `SECRET_KEY` is present in `.env` and `server/extensions.py` stays importable by blueprints.
- Weather data depends on `OPENWEATHER_API_KEY`, `OPENWEATHER_LAT`, and `OPENWEATHER_LON` in `.env`. Without them, `weather.json` is written as `{}` and the updater thread does not start.
- Prefer focused validation with `compileall` for Python-only edits, then manually exercise the relevant endpoint or page when database/browser behavior is involved.

For fuller setup, data-flow, and extension notes, see [README.md](README.md) and [doc.md](doc.md). Treat those documents as supplementary: verify paths and commands against the current tree before relying on them.
