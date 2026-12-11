import logging
from datetime import date

import mariadb

from database.connection import _get_connection

logger = logging.getLogger(__name__)


def create_user(username: str, password_hash: str, role: str = "admin") -> int | None:
    """
    Insert a new user in the users table.

    Args :
        username (str): unique login name.
        password_hash (str): hash of the password (never the clear password).
        role (str): role of the user, "admin" by default.

    Return :
        The id of the new user (int), or None if the insert failed
        (for example if the username already exists).
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
                (username, password_hash, role),
            )
            new_id: int | None = cursor.lastrowid
        # the pool uses autocommit=False : the insert must be committed
        conn.commit()
        return new_id

    except mariadb.IntegrityError:
        logger.error("User '%s' already exists", username)
        if conn:
            conn.rollback()
        return None

    except mariadb.Error:
        logger.exception("DB writing error (create_user)")
        if conn:
            conn.rollback()
        return None

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def _get_shooter_ids(
    cursor: "mariadb.Cursor", society_id: int | None, shooter_numbers: list[int]
) -> list[int | None]:
    """
    Get the id of each shooter number, and create the unknown shooters.

    A shooter number that is not in the shooters table yet is created without
    name (the listener fills the name when the shooter appears on a target).

    Args :
        cursor (mariadb.Cursor): cursor of the transaction in progress.
        society_id (int | None): id of the society, given to the shooters it
            creates (None if the group has no society).
        shooter_numbers (list[int]): shooter numbers (1 to 4).

    Return :
        The 4 shooter ids (list), in the order of the numbers.
        Free slots are None.
    """
    shooter_ids: list[int | None] = []

    for number in shooter_numbers:
        cursor.execute("SELECT id FROM shooters WHERE shooter_number = ?", (number,))
        row = cursor.fetchone()

        if row is None:
            # unknown shooter : create it in the society of the group
            cursor.execute(
                "INSERT INTO shooters (shooter_number, society_id) VALUES (?, ?)",
                (number, society_id),
            )
            shooter_ids.append(cursor.lastrowid)
        else:
            shooter_ids.append(row[0])

    # free slots stay NULL
    return shooter_ids + [None] * (4 - len(shooter_ids))


def create_group(
    name: str, society_id: int | None, shooter_numbers: list[int]
) -> int | None:
    """
    Insert a new group with its shooters, in one transaction.

    The shooters are stored in the first free slots (shooter_1, shooter_2...).

    Args :
        name (str): name of the group.
        society_id (int | None): id of the society of the group, or None.
        shooter_numbers (list[int]): shooter numbers (1 to 4, no duplicate).

    Return :
        The id of the new group (int), or None if the insert failed.
    """
    if not 1 <= len(shooter_numbers) <= 4:
        logger.error("A group needs 1 to 4 shooters, got %d", len(shooter_numbers))
        return None

    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            shooter_ids = _get_shooter_ids(cursor, society_id, shooter_numbers)

            cursor.execute(
                "INSERT INTO `groups` "
                "(name, society_id, shooter_1, shooter_2, shooter_3, shooter_4) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, society_id, *shooter_ids),
            )
            group_id: int | None = cursor.lastrowid

        # shooters and group are saved together, or not at all
        conn.commit()
        return group_id

    except mariadb.Error:
        logger.exception("DB writing error (create_group)")
        if conn:
            conn.rollback()
        return None

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def update_group(
    group_id: int, name: str, society_id: int | None, shooter_numbers: list[int]
) -> bool:
    """
    Change the name, the society and the shooters of a group, in one transaction.

    The shooters are stored in the first free slots (shooter_1, shooter_2...).
    The shooters removed from the group are kept in the shooters table.

    Args :
        group_id (int): id of the group to change.
        name (str): new name of the group.
        society_id (int | None): id of the new society of the group, or None.
        shooter_numbers (list[int]): shooter numbers (1 to 4, no duplicate).

    Return :
        True if the group was saved (bool), False if the update failed.
    """
    if not 1 <= len(shooter_numbers) <= 4:
        logger.error("A group needs 1 to 4 shooters, got %d", len(shooter_numbers))
        return False

    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            shooter_ids = _get_shooter_ids(cursor, society_id, shooter_numbers)

            cursor.execute(
                "UPDATE `groups` SET name = ?, society_id = ?, "
                "shooter_1 = ?, shooter_2 = ?, shooter_3 = ?, shooter_4 = ? "
                "WHERE id = ?",
                (name, society_id, *shooter_ids, group_id),
            )

        # shooters and group are saved together, or not at all
        conn.commit()
        return True

    except mariadb.Error:
        logger.exception("DB writing error (update_group)")
        if conn:
            conn.rollback()
        return False

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def delete_group(group_id: int) -> bool:
    """
    Delete a group. The shooters of the group are kept.

    The database refuses to delete a group that is used by a programm
    (foreign key) : check count_group_programms() before.

    Args :
        group_id (int): id of the group to delete.

    Return :
        True if the group was deleted (bool), False if the delete failed.
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM `groups` WHERE id = ?", (group_id,))

        conn.commit()
        return True

    except mariadb.Error:
        logger.exception("DB writing error (delete_group)")
        if conn:
            conn.rollback()
        return False

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def create_society(name: str, location: str) -> int | None:
    """
    Insert a new society.

    Args :
        name (str): name of the society.
        location (str): location of the society (must be unique).

    Return :
        The id of the new society (int), or None if the insert failed.
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO societies (name, location) VALUES (?, ?)",
                (name, location),
            )
            society_id: int | None = cursor.lastrowid

        conn.commit()
        return society_id

    except mariadb.Error:
        logger.exception("DB writing error (create_society)")
        if conn:
            conn.rollback()
        return None

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def update_society(society_id: int, name: str, location: str) -> bool:
    """
    Change the name and the location of a society.

    Args :
        society_id (int): id of the society to change.
        name (str): new name of the society.
        location (str): new location of the society (must be unique).

    Return :
        True if the society was saved (bool), False if the update failed.
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE societies SET name = ?, location = ? WHERE id = ?",
                (name, location, society_id),
            )

        conn.commit()
        return True

    except mariadb.Error:
        logger.exception("DB writing error (update_society)")
        if conn:
            conn.rollback()
        return False

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def delete_society(society_id: int) -> bool:
    """
    Delete a society. Its shooters are kept, without society.

    The database refuses to delete a society that is used by a group
    (foreign key) : check the group count before.

    Args :
        society_id (int): id of the society to delete.

    Return :
        True if the society was deleted (bool), False if the delete failed.
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            # detach the shooters first, the foreign key would refuse the delete
            cursor.execute(
                "UPDATE shooters SET society_id = NULL WHERE society_id = ?",
                (society_id,),
            )
            cursor.execute("DELETE FROM societies WHERE id = ?", (society_id,))

        # detach and delete are saved together, or not at all
        conn.commit()
        return True

    except mariadb.Error:
        logger.exception("DB writing error (delete_society)")
        if conn:
            conn.rollback()
        return False

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def update_shooter(
    shooter_id: int,
    number: int,
    name: str | None,
    birthdate: date | None,
    society_id: int | None,
) -> bool:
    """
    Change the number, the name, the birthdate and the society of a shooter.

    Args :
        shooter_id (int): id of the shooter (the id of the table, not the number).
        number (int): new shooter number (must be unique).
        name (str | None): new name, None for no name.
        birthdate (date | None): new birthdate, None for no birthdate.
        society_id (int | None): id of the new society, None for no society.

    Return :
        True if the shooter was saved (bool), False if the update failed
        (for example if the number is already used by another shooter).
    """
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "UPDATE shooters SET shooter_number = ?, name = ?, birthdate = ?, "
                "society_id = ? WHERE id = ?",
                (number, name, birthdate, society_id, shooter_id),
            )

        conn.commit()
        return True

    except mariadb.Error:
        logger.exception("DB writing error (update_shooter)")
        if conn:
            conn.rollback()
        return False

    finally:
        # give the connection back to the pool
        if conn:
            conn.close()


def create_shooter(
    number: int,
    name: str | None,
    birthdate: date | None,
    society_id: int | None,
) -> int | None:
    """Insert a shooter and return its id, or None if the insert failed."""
    conn: mariadb.Connection | None = None

    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO shooters "
                "(shooter_number, name, birthdate, society_id) VALUES (?, ?, ?, ?)",
                (number, name, birthdate, society_id),
            )
            shooter_id: int | None = cursor.lastrowid

        conn.commit()
        return shooter_id

    except mariadb.Error:
        logger.exception("DB writing error (create_shooter)")
        if conn:
            conn.rollback()
        return None

    finally:
        if conn:
            conn.close()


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
    min_age: int | None,
    max_age: int | None,
    weapon_id: int | None,
) -> int | None:
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "INSERT INTO competition_categories "
                "(competition_id, name, min_age, max_age, weapon_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (competition_id, name, min_age, max_age, weapon_id),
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
            cursor.execute(
                "INSERT INTO competition_programs "
                "(competition_id, programm_id, status, override_category_id) "
                "VALUES (?, ?, ?, ?) "
                "ON DUPLICATE KEY UPDATE status = VALUES(status), "
                "override_category_id = VALUES(override_category_id)",
                (competition_id, programm_id, status, override_category_id),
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
