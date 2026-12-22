import logging
from datetime import date
from typing import NamedTuple

import mariadb

from database.connection import _get_connection, execute_request
from database.reader import ShooterRow, _society_label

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


class User(NamedTuple):
    """A row of the users table."""

    id: int
    username: str
    password_hash: str
    role: str


def _fetch_user(request: str, params: tuple) -> User | None:
    """
    Run a SELECT on the users table and build a User from the first row.

    Args :
        request (str): SQL statement selecting id, username, password_hash, role.
        params (tuple): values that replace the "?" placeholders.

    Return :
        The user (User), or None if no row matches.
    """
    try:
        rows = execute_request(request, params)
    except mariadb.Error:
        logger.exception("DB reading error on the users table")
        raise

    if not rows:
        return None

    # init the user from the first row
    return User(*rows[0])


def get_user_by_username(username: str) -> User | None:
    """
    Get a user from his username.

    Args :
        username (str): the login name.

    Return :
        The user (User), or None if the username does not exist.
    """
    request = "SELECT id, username, password_hash, role FROM users WHERE username = ?"
    return _fetch_user(request, (username,))


def get_user_by_id(user_id: int) -> User | None:
    """
    Get a user from his id.

    Args :
        user_id (int): the id of the user.

    Return :
        The user (User), or None if the id does not exist.
    """
    request = "SELECT id, username, password_hash, role FROM users WHERE id = ?"
    return _fetch_user(request, (user_id,))


class Society(NamedTuple):
    """A row of the societies table, with the text to show in the pages."""

    id: int
    label: str


class GroupShooter(NamedTuple):
    """A shooter of a group. The name is None until the listener receives it."""

    number: int
    name: str | None


class Group(NamedTuple):
    """A group with its society and its shooters (4 slots, None if empty)."""

    id: int
    name: str
    society_id: int | None
    society: str
    shooters: list[GroupShooter | None]

    @property
    def shooter_numbers(self) -> list[int | None]:
        """The 4 shooter numbers, None for a free slot (used by the edit popup)."""
        return [shooter.number if shooter else None for shooter in self.shooters]


def list_societies() -> list[Society]:
    """
    Get all the societies, sorted by name.

    Args :
        None

    Return :
        The list of societies (list[Society]), empty if there is none.
    """
    request = "SELECT id, name, location FROM societies ORDER BY name, location"
    try:
        rows = execute_request(request, ())
    except mariadb.Error:
        logger.exception("DB reading error on the societies table")
        raise

    return [
        Society(row[0], _society_label(row[0], row[1], row[2])) for row in rows or []
    ]


_GROUPS_QUERY: str = (
    "SELECT g.id, g.name, so.id, so.name, so.location, "
    "s1.shooter_number, s1.name, s2.shooter_number, s2.name, "
    "s3.shooter_number, s3.name, s4.shooter_number, s4.name "
    "FROM `groups` g "
    "LEFT JOIN societies so ON so.id = g.society_id "
    "LEFT JOIN shooters s1 ON s1.id = g.shooter_1 "
    "LEFT JOIN shooters s2 ON s2.id = g.shooter_2 "
    "LEFT JOIN shooters s3 ON s3.id = g.shooter_3 "
    "LEFT JOIN shooters s4 ON s4.id = g.shooter_4 "
)


def _build_group(row: list) -> Group:
    """
    Build a Group from a row of _GROUPS_QUERY.

    Args :
        row (list): the row (group, society, then 4 pairs shooter number / name).

    Return :
        The group (Group).
    """
    society = "" if row[2] is None else _society_label(row[2], row[3], row[4])

    # the shooters come as (number, name) pairs from the 6th column
    shooters: list[GroupShooter | None] = []
    for slot in range(4):
        number = row[5 + slot * 2]
        name = row[6 + slot * 2]
        shooters.append(None if number is None else GroupShooter(number, name))

    return Group(row[0], row[1] or "", row[2], society, shooters)


def _fetch_groups(where: str, params: tuple) -> list[Group]:
    """
    Run _GROUPS_QUERY with a filter and build the groups.

    Args :
        where (str): WHERE clause (with its "?" placeholders), or "" for no filter.
        params (tuple): values that replace the "?" placeholders.

    Return :
        The list of groups (list[Group]), sorted by id.
    """
    try:
        rows = execute_request(f"{_GROUPS_QUERY}{where} ORDER BY g.id", params)
    except mariadb.Error:
        logger.exception("DB reading error on the groups table")
        raise

    return [_build_group(row) for row in rows or []]


def list_groups() -> list[Group]:
    """
    Get all the groups with their society and their shooters.

    Args :
        None

    Return :
        The list of groups (list[Group]), sorted by id, empty if there is none.
    """
    return _fetch_groups("", ())


def get_group(group_id: int) -> Group | None:
    """
    Get one group with its society and its shooters.

    Args :
        group_id (int): id of the group.

    Return :
        The group (Group), or None if the id does not exist.
    """
    groups = _fetch_groups("WHERE g.id = ?", (group_id,))
    return groups[0] if groups else None


def group_exists(name: str, society_id: int | None, exclude_id: int = 0) -> bool:
    """
    Check if a group with this name already exists in this society.

    Args :
        name (str): name of the group.
        society_id (int | None): id of the society, None for a group without
            society (only the groups without society are compared).
        exclude_id (int): id of a group to ignore (the group being edited).

    Return :
        True if the group exists (bool), else False.
    """
    # "<=>" is the NULL-safe equal : NULL <=> NULL is true, NULL = NULL is not
    request = (
        "SELECT 1 FROM `groups` WHERE name = ? AND society_id <=> ? AND id <> ? LIMIT 1"
    )
    try:
        rows = execute_request(request, (name, society_id, exclude_id))
    except mariadb.Error:
        logger.exception("DB reading error on the groups table")
        raise

    return bool(rows)


def count_group_programms(group_id: int) -> int:
    """
    Count the programms (shooting results) linked to a group.

    A group used by programms must not be deleted.

    Args :
        group_id (int): id of the group.

    Return :
        The number of programms of the group (int).
    """
    request = (
        "SELECT (SELECT COUNT(*) FROM programm WHERE group_id = ?) + "
        "(SELECT COUNT(*) FROM competition_programs WHERE group_id = ?)"
    )
    try:
        rows = execute_request(request, (group_id, group_id))
    except mariadb.Error:
        logger.exception("DB reading error on the programm table")
        raise

    return int(rows[0][0]) if rows else 0


class SocietyDetail(NamedTuple):
    """A society with the number of shooters and groups that use it."""

    id: int
    name: str
    location: str
    shooter_count: int
    group_count: int

    @property
    def label(self) -> str:
        """The text shown for the society, for example "Tir Club (Lausanne)"."""
        return _society_label(self.id, self.name, self.location)


_SOCIETIES_QUERY: str = (
    "SELECT so.id, so.name, so.location, "
    "(SELECT COUNT(*) FROM shooters sh WHERE sh.society_id = so.id), "
    "(SELECT COUNT(*) FROM `groups` g WHERE g.society_id = so.id) "
    "FROM societies so "
)


def _fetch_societies(where: str, params: tuple) -> list[SocietyDetail]:
    """
    Run _SOCIETIES_QUERY with a filter and build the societies.

    Args :
        where (str): WHERE clause (with its "?" placeholders), or "" for no filter.
        params (tuple): values that replace the "?" placeholders.

    Return :
        The list of societies (list[SocietyDetail]), sorted by name.
    """
    request = f"{_SOCIETIES_QUERY}{where} ORDER BY so.name, so.location"
    try:
        rows = execute_request(request, params)
    except mariadb.Error:
        logger.exception("DB reading error on the societies table")
        raise

    return [
        SocietyDetail(row[0], row[1] or "", row[2] or "", int(row[3]), int(row[4]))
        for row in rows or []
    ]


def list_societies_detail() -> list[SocietyDetail]:
    """
    Get all the societies with their number of shooters and groups.

    Args :
        None

    Return :
        The list of societies (list[SocietyDetail]), empty if there is none.
    """
    return _fetch_societies("", ())


def get_society(society_id: int) -> SocietyDetail | None:
    """
    Get one society with its number of shooters and groups.

    Args :
        society_id (int): id of the society.

    Return :
        The society (SocietyDetail), or None if the id does not exist.
    """
    societies = _fetch_societies("WHERE so.id = ?", (society_id,))
    return societies[0] if societies else None


def society_exists(location: str, exclude_id: int = 0) -> bool:
    """
    Check if a society already exists at this location (the column is UNIQUE).

    Args :
        location (str): location of the society.
        exclude_id (int): id of a society to ignore (the society being edited).

    Return :
        True if the location is already used (bool), else False.
    """
    request = "SELECT 1 FROM societies WHERE location = ? AND id <> ? LIMIT 1"
    try:
        rows = execute_request(request, (location, exclude_id))
    except mariadb.Error:
        logger.exception("DB reading error on the societies table")
        raise

    return bool(rows)


_SHOOTERS_FROM: str = (
    "FROM shooters sh LEFT JOIN societies so ON so.id = sh.society_id "
)


def _escape_like(text: str) -> str:
    """
    Escape the characters that have a meaning in a LIKE pattern.

    Args :
        text (str): the text typed by the user.

    Return :
        The text where "\\", "%" and "_" are escaped (str).
    """
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _shooters_filter(search: str) -> tuple[str, tuple]:
    """
    Build the WHERE clause of the shooters search.

    Args :
        search (str): text to find in the number, name or society (can be empty).

    Return :
        The WHERE clause with its "?" placeholders, and their values (tuple).
        An empty search gives no filter.
    """
    if not search:
        return "", ()

    pattern: str = f"%{_escape_like(search)}%"
    where = (
        "WHERE CAST(sh.shooter_number AS CHAR) LIKE ? "
        "OR sh.name LIKE ? OR so.name LIKE ? OR so.location LIKE ? "
    )
    return where, (pattern, pattern, pattern, pattern)


def search_shooters(
    search: str, page: int, per_page: int
) -> tuple[list[ShooterRow], int]:
    """
    Get one page of shooters, the most recent first (sorted by id, descending).

    Only one page is read from the database, to not load all the shooters.

    Args :
        search (str): text to find in the number, name or society (can be empty).
        page (int): number of the page, starting at 1.
        per_page (int): number of shooters per page.

    Return :
        The shooters of the page (list[ShooterRow]) and the total number of
        shooters that match the search (int).
    """
    where, params = _shooters_filter(search)

    count_request = f"SELECT COUNT(*) {_SHOOTERS_FROM}{where}"
    page_request = (
        "SELECT sh.id, sh.shooter_number, sh.name, sh.birthdate, sh.society_id, "
        "so.name, so.location "
        f"{_SHOOTERS_FROM}{where}"
        "ORDER BY sh.id DESC LIMIT ? OFFSET ?"
    )
    try:
        count_rows = execute_request(count_request, params)
        total: int = int(count_rows[0][0]) if count_rows else 0

        rows = execute_request(page_request, (*params, per_page, (page - 1) * per_page))
    except mariadb.Error:
        logger.exception("DB reading error on the shooters table")
        raise

    shooters = [
        ShooterRow(
            row[0],
            row[1],
            row[2],
            row[3],
            row[4],
            "" if row[4] is None else _society_label(row[4], row[5], row[6]),
        )
        for row in rows or []
    ]
    return shooters, total


def shooter_number_exists(number: int, exclude_id: int = 0) -> bool:
    """
    Check if a shooter already has this number (the column is UNIQUE).

    Args :
        number (int): shooter number.
        exclude_id (int): id of a shooter to ignore (the shooter being edited).

    Return :
        True if the number is already used (bool), else False.
    """
    request = "SELECT 1 FROM shooters WHERE shooter_number = ? AND id <> ? LIMIT 1"
    try:
        rows = execute_request(request, (number, exclude_id))
    except mariadb.Error:
        logger.exception("DB reading error on the shooters table")
        raise

    return bool(rows)
