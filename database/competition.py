import logging
from datetime import date

import mariadb

from database.connection import _get_connection, execute_request
from database.reader import format_time

logger = logging.getLogger(__name__)


def queue_program_for_active_competition(programm_id: int) -> bool:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT IGNORE INTO competition_programs "
                "(competition_id, programm_id, status) "
                "SELECT c.id, p.id, 'pending' "
                "FROM competitions c "
                "INNER JOIN programm p ON p.id = ? "
                "WHERE c.is_active = 1 AND p.end_time IS NOT NULL "
                "AND p.score_base10 IS NOT NULL",
                (programm_id,),
            )
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (queue_program_for_active_competition)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def list_competitions() -> list[dict]:
    request = (
        "SELECT id, name, competition_date, is_active "
        "FROM competitions ORDER BY competition_date DESC, id DESC"
    )
    rows = execute_request(request, ())
    return [
        {
            "id": row[0],
            "name": row[1],
            "date": row[2],
            "is_active": bool(row[3]),
        }
        for row in rows or []
    ]


def get_competition(competition_id: int) -> dict | None:
    request = (
        "SELECT id, name, competition_date, is_active "
        "FROM competitions WHERE id = ?"
    )
    rows = execute_request(request, (competition_id,))
    if not rows:
        return None
    row = rows[0]
    return {
        "id": row[0],
        "name": row[1],
        "date": row[2],
        "is_active": bool(row[3]),
    }


def list_competition_categories(competition_id: int) -> list[dict]:
    request = (
        "SELECT c.id, c.name, c.category_type, c.min_age, c.max_age, "
        "c.weapon_id, w.name "
        "FROM competition_categories c "
        "LEFT JOIN weapons w ON w.id = c.weapon_id "
        "WHERE c.competition_id = ? ORDER BY c.name, c.id"
    )
    rows = execute_request(request, (competition_id,))
    return [
        {
            "id": row[0],
            "name": row[1],
            "category_type": row[2],
            "min_age": row[3],
            "max_age": row[4],
            "weapon_id": row[5],
            "weapon": row[6],
        }
        for row in rows or []
    ]


def list_weapons() -> list[dict]:
    rows = execute_request("SELECT id, name FROM weapons ORDER BY name", ())
    return [{"id": row[0], "name": row[1]} for row in rows or []]


def _competition_program_rows(
    request: str, params: tuple
) -> list[dict]:
    rows = execute_request(request, params)
    return [
        {
            "id": row[0],
            "date": row[1],
            "start_time": format_time(row[2]),
            "end_time": format_time(row[3]),
            "score_base10": row[4],
            "score_base100": row[5],
            "shooter_id": row[6],
            "shooter_number": row[7],
            "shooter_name": row[8],
            "birthdate": row[9],
            "weapon_id": row[10],
            "weapon": row[11],
            "target_number": row[12],
            "program_group_id": row[13],
            "status": row[14] if len(row) > 14 else None,
            "override_category_id": row[15] if len(row) > 15 else None,
            "override_category": row[16] if len(row) > 16 else None,
            "score_override": row[17] if len(row) > 17 else None,
            "group_id": row[18] if len(row) > 18 else row[13],
            "group_name": row[19] if len(row) > 19 else None,
        }
        for row in rows or []
    ]


_COMPETITION_PROGRAM_FIELDS = (
    "p.id, p.`date`, p.start_time, p.end_time, p.score_base10, p.score_base100, "
    "p.shooters_id, s.shooter_number, s.name, s.birthdate, p.weapon_id, w.name, "
    "p.target_number, p.group_id"
)


def search_completed_programs(
    competition_id: int, search: str = ""
) -> list[dict]:
    request = (
        f"SELECT {_COMPETITION_PROGRAM_FIELDS} "
        "FROM programm p "
        "LEFT JOIN shooters s ON s.id = p.shooters_id "
        "LEFT JOIN weapons w ON w.id = p.weapon_id "
        "LEFT JOIN competition_programs cp "
        "ON cp.programm_id = p.id AND cp.competition_id = ? "
        "WHERE p.end_time IS NOT NULL AND p.score_base10 IS NOT NULL "
        "AND cp.programm_id IS NULL "
        "AND (? = '' OR CAST(p.id AS CHAR) LIKE ? "
        "OR CAST(s.shooter_number AS CHAR) LIKE ? "
        "OR COALESCE(s.name, '') LIKE ? OR COALESCE(w.name, '') LIKE ?) "
        "ORDER BY p.`date` DESC, p.end_time DESC LIMIT 100"
    )
    term = f"%{search.strip()}%"
    rows = _competition_program_rows(
        request, (competition_id, search.strip(), term, term, term, term)
    )
    return rows


def list_competition_programs(competition_id: int) -> list[dict]:
    request = (
        f"SELECT {_COMPETITION_PROGRAM_FIELDS}, cp.status, "
        "cp.override_category_id, c.name, cp.score_override, "
        "cp.group_id, cg.name "
        "FROM competition_programs cp "
        "INNER JOIN programm p ON p.id = cp.programm_id "
        "LEFT JOIN shooters s ON s.id = p.shooters_id "
        "LEFT JOIN weapons w ON w.id = p.weapon_id "
        "LEFT JOIN competition_categories c ON c.id = cp.override_category_id "
        "LEFT JOIN `groups` cg ON cg.id = cp.group_id "
        "WHERE cp.competition_id = ? "
        "ORDER BY FIELD(cp.status, 'pending', 'exception', 'included'), "
        "p.`date` DESC, p.end_time DESC"
    )
    return _competition_program_rows(request, (competition_id,))


def get_active_competition_id() -> int | None:
    rows = execute_request(
        "SELECT id FROM competitions WHERE is_active = 1 LIMIT 1", ()
    )
    return int(rows[0][0]) if rows else None


def list_active_target_programs() -> list[dict]:
    request = (
        "SELECT p.id, p.target_number, s.shooter_number, s.name, w.name, "
        "COALESCE(SUM(sh.score_base10), 0), COUNT(sh.id) "
        "FROM `current` cur "
        "INNER JOIN programm p ON p.id = cur.programm_id "
        "LEFT JOIN shooters s ON s.id = p.shooters_id "
        "LEFT JOIN weapons w ON w.id = p.weapon_id "
        "LEFT JOIN series se ON se.programm_id = p.id "
        "LEFT JOIN shots sh ON sh.series_id = se.id "
        "WHERE p.end_time IS NULL "
        "GROUP BY p.id, p.target_number, s.shooter_number, s.name, w.name "
        "ORDER BY p.target_number"
    )
    rows = execute_request(request, ())
    return [
        {
            "id": row[0],
            "target_number": row[1] + 1,
            "shooter_number": row[2],
            "shooter_name": row[3],
            "weapon": row[4],
            "score": int(row[5] or 0),
            "shots": int(row[6] or 0),
        }
        for row in rows or []
    ]


def create_competition(name: str, competition_date: date) -> int | None:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO competitions (name, competition_date) VALUES (?, ?)",
                (name, competition_date),
            )
            competition_id = cursor.lastrowid
        conn.commit()
        return competition_id
    except mariadb.Error:
        logger.exception("DB writing error (create_competition)")
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()


def create_competition_category(
    competition_id: int,
    name: str,
    category_type: str,
    min_age: int | None,
    max_age: int | None,
    weapon_id: int | None,
) -> int | None:
    if category_type not in {"individual", "group"}:
        logger.error("Invalid competition category type: %r", category_type)
        return None

    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO competition_categories "
                "(competition_id, name, category_type, min_age, max_age, weapon_id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    competition_id,
                    name,
                    category_type,
                    min_age,
                    max_age,
                    weapon_id,
                ),
            )
            category_id = cursor.lastrowid
        conn.commit()
        return category_id
    except mariadb.Error:
        logger.exception("DB writing error (create_competition_category)")
        if conn:
            conn.rollback()
        return None
    finally:
        if conn:
            conn.close()


def set_competition_active(competition_id: int, active: bool) -> bool:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            if active:
                cursor.execute(
                    "UPDATE competitions SET is_active = 0 WHERE is_active = 1"
                )
            cursor.execute(
                "UPDATE competitions SET is_active = ? WHERE id = ?",
                (int(active), competition_id),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return False
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (set_competition_active)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def save_competition_program(
    competition_id: int,
    programm_id: int,
    status: str,
    override_category_id: int | None = None,
    group_id: int | None = None,
) -> bool:
    if status not in {"pending", "included", "exception"}:
        logger.error("Invalid competition program status: %r", status)
        return False

    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            if override_category_id is not None:
                cursor.execute(
                    "SELECT 1 FROM competition_categories "
                    "WHERE id = ? AND competition_id = ?",
                    (override_category_id, competition_id),
                )
                if cursor.fetchone() is None:
                    conn.rollback()
                    return False
            if group_id is not None:
                cursor.execute(
                    "SELECT 1 FROM programm p "
                    "INNER JOIN `groups` g ON g.id = ? "
                    "WHERE p.id = ? AND (g.shooter_1 = p.shooters_id "
                    "OR g.shooter_2 = p.shooters_id "
                    "OR g.shooter_3 = p.shooters_id "
                    "OR g.shooter_4 = p.shooters_id)",
                    (group_id, programm_id),
                )
                if cursor.fetchone() is None:
                    conn.rollback()
                    return False
            cursor.execute(
                "INSERT INTO competition_programs "
                "(competition_id, programm_id, status, override_category_id, group_id) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON DUPLICATE KEY UPDATE status = VALUES(status), "
                "override_category_id = VALUES(override_category_id), "
                "group_id = VALUES(group_id)",
                (
                    competition_id,
                    programm_id,
                    status,
                    override_category_id,
                    group_id,
                ),
            )
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (save_competition_program)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def set_competition_program_group(
    competition_id: int,
    programm_id: int,
    group_id: int | None,
    forced_duplicate: bool = False,
) -> bool:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            if group_id is not None:
                cursor.execute(
                    "SELECT 1 FROM programm p "
                    "INNER JOIN `groups` g ON g.id = ? "
                    "WHERE p.id = ? AND (g.shooter_1 = p.shooters_id "
                    "OR g.shooter_2 = p.shooters_id "
                    "OR g.shooter_3 = p.shooters_id "
                    "OR g.shooter_4 = p.shooters_id)",
                    (group_id, programm_id),
                )
                if cursor.fetchone() is None:
                    conn.rollback()
                    return False
            cursor.execute(
                "UPDATE competition_programs SET group_id = ?, "
                "status = CASE WHEN ? = 1 THEN 'exception' ELSE status END "
                "WHERE competition_id = ? AND programm_id = ?",
                (group_id, int(forced_duplicate), competition_id, programm_id),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return False
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (set_competition_program_group)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def remove_competition_program(competition_id: int, programm_id: int) -> bool:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "DELETE FROM competition_programs "
                "WHERE competition_id = ? AND programm_id = ?",
                (competition_id, programm_id),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return False
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (remove_competition_program)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()


def set_competition_program_score(
    competition_id: int, programm_id: int, score: int | None
) -> bool:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM competition_programs "
                "WHERE competition_id = ? AND programm_id = ? AND status <> 'pending'",
                (competition_id, programm_id),
            )
            if cursor.fetchone() is None:
                conn.rollback()
                return False
            cursor.execute(
                "UPDATE competition_programs SET score_override = ? "
                "WHERE competition_id = ? AND programm_id = ?",
                (score, competition_id, programm_id),
            )
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (set_competition_program_score)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()
