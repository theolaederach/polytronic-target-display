# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

The sections below complete AGENTS.md (which predates the competition and widget features) and do not repeat it.

## Additional commands

- Full stack with MariaDB: `docker compose up -d --build` (add an admin with `docker compose exec app python create_admin.py <username>`)
- Production entry point, as in the Dockerfile: `gunicorn --workers 1 --threads 4 --bind 0.0.0.0:5000 wsgi:app`
- Add the competition/widget tables to an existing database: `mysql -u <user> -p <db_name> < database/src/add_competitions.sql`

No linter is configured. To exercise the live display without the shooting system, send packets to TCP port 4000 from an IP in `ALLOWED_IPS_LISTENER`; README.md has a full sample session.

## Data flow

1. The listener receives a packet sequence per target: `_NAME` (shooter), `_PRCH` (programme start), `_GRPH` (series start), `_SHOT`, `_SUBT` (series end), `_PRST` (programme end).
2. The matching `InitTarget` method in `database/writer.py` writes `programm` → `series` → `shots`, and records the active ids in the `current` table. Totals are only computed when a series or programme finishes; starting a new one force-finishes the previous one.
3. `programm_finish` also inserts the programme as `pending` in the active competition, if there is one.
4. The browser polls `/api/shots/targets/all` every 2 s (`static/js/update-target.js`). `database/reader.py` finds what to show through the `current` table.

Series of type 2 are created with `show = 0`, so their shots stay hidden from the live display until the series ends.

Importing `database.connection` opens the connection pool, and importing `database.writer` builds the `targets` list with one `InitTarget` per target. Almost any import of the app therefore needs the database.

`wsgi.py` starts the listener and the weather thread at import time, and `InitTarget` keeps state in memory. Always run a single gunicorn worker.

## Competitions and widget

- `server/routes/competition.py` has no blueprint of its own: `register_competition_routes()` attaches its views to the admin blueprint, so they are covered by its login check. Register new competition views there.
- Only one competition is active at a time (`set_competition_active` deactivates the others).
- A programme in a competition is `pending`, `included` or `exception`; only the last two are ranked. `override_category_id` assigns it to a category manually and `score_override` replaces its score.
- Ranking rules live only in `server/competition_rankings.py` (best score per shooter and category, ties share a place). The admin pages and the public widget API both use it.
- The fullscreen page shows the active competition's slideshow (`static/js/widget.js`), served by the public endpoints under `/api/widget`. Slides are synchronised between screens using `server_time_ms`. Slide text goes through a small Markdown renderer that builds DOM nodes; do not switch it to `innerHTML`.
- Slide images are uploaded to `server/static/uploads/widgets/`, which is not on a Docker volume: they are lost when the container is recreated.

## Database pitfalls

- `create_structure.sql` drops and recreates most tables, including `users` (despite its comment). Never run it on a database holding data; put upgrades in a separate non-destructive script like `add_competitions.sql`, and keep both in sync.
- The schema name `polytronic-target-display` is hard-coded in the SQL script and in `InitTarget.write_shooter`, so another `DATABASE_NAME` does not fully work.
- The pool uses `autocommit=False` and `execute_request` never commits: use it for reads only. Writes use `_get_connection()` with an explicit commit/rollback, as in `database/admin.py`.
- GUIDs are reused by the shooting system. They are unique only within their parent (see the unique indexes), so reference rows by `id`.
- `shooters.id` and `shooters.shooter_number` are different values. `programm.shooters_id` holds the former.

## Known documentation errors

- README.md gives the schema path as `database/create_structure.sql`; the real path is `database/src/create_structure.sql`.
- `.gitignore` excludes `test.*`, so files such as `test.py` or `test.html` are silently left out of git.
