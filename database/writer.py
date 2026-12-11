# Title : database/Writer
# Author : Théo
# Last update : 30.10.2026
# Description : Module for Write the data into the db
#               and manage the target with InitTarget()
import logging
import os
from datetime import date

import mariadb

logger = logging.getLogger(__name__)

from database.connection import _get_connection, execute_request
from database.reader import get_current


def getShooterByNumber(shooter_number: int) -> tuple[int, str]:
    request = "SELECT s.id, s.name from shooters s WHERE  s.shooter_number = ?;"

    result = execute_request(request, (shooter_number,))
    if result:
        try:
            id = int(result[0][0])
            name = result[0][1]
            return (id, name)
        except TypeError:
            return (0, "???")
    else:
        return (0, "???")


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


class InitTarget:
    """
    State manager and writer for a specific target.
    """

    def __init__(self, target_number: int) -> None:
        """
        Initializes the target by setting the current program and series.
        """
        self.target_number = target_number
        self.current_programm_id: int | None
        self.current_serie_id: int | None

        # create the reference of the current target in the db
        query_set_current = (
            "INSERT INTO `current` "
            "(target_number, programm_id, series_id) "
            "SELECT ?, NULL, NULL "
            "WHERE NOT EXISTS ( "
            "    SELECT 1 FROM `current` "
            "    WHERE `current`.target_number = ?);"
        )
        args = (self.target_number, self.target_number)
        self._execute_write(query_set_current, args)

        # get the current id of the programm and the series from the db
        self._update()

    def _update(self) -> None:
        query_get_current_id = (
            "SELECT c.programm_id, c.series_id "
            "FROM `current` c "
            "WHERE c.target_number = ?;"
        )
        currents_id = execute_request(query_get_current_id, (self.target_number,))
        if currents_id:
            for data in currents_id:
                self.current_programm_id = data[0]
                self.current_serie_id = data[1]

        else:
            self.current_programm_id = None
            self.current_serie_id = None

    def _execute_write(
        self, query: str, params: tuple, get_id: bool = False
    ) -> int | None:
        """
        Internal helper to execute a write query with error handling.

        Args:
            query (str): the SQL query to execute
            params (tuple): the values that replace "?" in the query.
            get_id (bool): return the id of the last insert query if True

        Returns:
            The id of the last insert query or None if get_id is False or an error occurs
        """
        conn = None
        cursor = None

        try:
            conn = _get_connection()
            cursor = conn.cursor()
            cursor.execute(query, params)
            conn.commit()
            if get_id:
                cursor.execute("SELECT LAST_INSERT_ID() AS inserted_id;")
                last_id_insered = cursor.fetchone()[0]
                return last_id_insered
            else:
                return None

        except mariadb.IntegrityError:
            logger.error(
                "DB writing error (duplicate ?) (query=%s, args=%s)", query[:40], params
            )
            if conn:
                conn.rollback()
            return None

        except mariadb.Error:
            logger.exception("DB writing error (query=%s)", query[:40])
            if conn:
                conn.rollback()
            return None
        finally:
            if cursor:
                cursor.close()
            if conn:
                conn.close()

    def write_shooter(self, shooter_number: int, shooter_name: str) -> None:
        """
        Create a new shooter related to his shooter number with his name,
        or edit his name if the value from the listener change.
        """
        # writer.py –  insert a shooter only if the number is new
        insert_query = """
            INSERT IGNORE
            INTO `polytronic-target-display`.shooters (shooter_number, name)
            VALUES (?, ?);
        """
        _ = self._execute_write(insert_query, (shooter_number, shooter_name))

    def start_programm(
        self,
        shooter_number: int,
        weapon_id: int,
        time: str,
        guid: str,
        target_type: str = "A10",
    ) -> None:
        # The target type is not automaticlay set yet. to do later

        # force the programm to finish if a new begin
        self.programm_finish(time)

        insert_query = (
            "INSERT INTO programm (shooters_id, weapon_id, target_number, target_type, "
            "start_time, `date`, GUID) VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        shooter_id, _ = getShooterByNumber(shooter_number)
        current_date = date.today()
        new_id = self._execute_write(
            insert_query,
            (
                shooter_id,
                weapon_id,
                self.target_number,
                target_type,
                time,
                current_date,
                guid,
            ),
            get_id=True,
        )

        if new_id is None:
            # INSERT failed (duplicate GUID, DB down...) : keep the previous state
            logger.error(
                "Programm not save (target %r, programm guid : %r)",
                self.target_number,
                guid,
            )
            return

        self.current_programm_id = new_id

        # update the current programm_id on the db
        update_query = "UPDATE `current` SET programm_id = ? WHERE target_number = ?;"
        self._execute_write(update_query, (new_id, self.target_number))

    def start_serie(self, serie_type: int, time: str, guid: str) -> None:
        # Force the last serie to finish if a new begin
        self.serie_finish(time)

        programm_id, _ = get_current(self.target_number)
        if programm_id is None:
            logger.error(
                "Serie without active programm (target %r)", self.target_number
            )
            return

        insert_query = (
            "INSERT INTO series (programm_id, type, start_time, "
            "`show`, GUID) VALUES (?, ?, ?, ?, ?)"
        )
        showed = 0 if serie_type == 2 else 1

        new_id = self._execute_write(
            insert_query,
            (programm_id, serie_type, time, showed, guid),
            get_id=True,
        )

        update_query = "UPDATE `current` SET series_id = ? WHERE target_number = ?;"

        if new_id is None:
            # INSERT failed (duplicate GUID, DB down...) : keep the previous state
            logger.error(
                "Serie not save (target %r, serie guid : %r",
                self.target_number,
                guid,
            )
            # update the current serie id ans et it to None
            self._execute_write(update_query, (None, self.target_number))
            return

        self.current_serie_id = new_id

        # update the current serie id on the db
        self._execute_write(update_query, (new_id, self.target_number))

    def serie_finish(self, time: str) -> None:
        from database.reader import listScore

        if not self.current_serie_id:
            return
        update_query = (
            "UPDATE series SET `show` = ?, "
            "score_base10 = ?, score_base100 = ?, end_time = ? WHERE id = ?"
        )
        score_base10 = sum(listScore(self.current_serie_id, "shots", max=10))
        score_base100 = sum(listScore(self.current_serie_id, "shots", max=100))
        self._execute_write(
            update_query,
            (1, score_base10, score_base100, time, self.current_serie_id),
        )

    def programm_finish(self, time) -> None:
        from database.reader import listScore

        if not self.current_programm_id:
            return
        score_base10 = sum(listScore(self.current_programm_id, "series", max=10))
        score_base100 = sum(listScore(self.current_programm_id, "series", max=100))
        update_query = (
            "UPDATE programm SET score_base10 = ?, "
            "score_base100 = ?, end_time = ? WHERE id = ?"
        )
        self._execute_write(
            update_query,
            (score_base10, score_base100, time, self.current_programm_id),
        )
        if not queue_program_for_active_competition(self.current_programm_id):
            logger.error(
                "Finished program %r could not be proposed for the active competition",
                self.current_programm_id,
            )

    def shot(
        self,
        pos_x: float,
        pos_y: float,
        score_10: int,
        score_100: int,
        time: str,
        guid: str,
    ) -> None:
        _, serie_id = get_current(self.target_number)
        if serie_id is None:
            logger.error(
                "unable to insert a shot without active serie. (target %r)",
                self.target_number,
            )
            return

        insert_query = (
            "INSERT INTO shots (x, y, time, score_base10, score_base100, series_id, GUID) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        self._execute_write(
            insert_query,
            (pos_x, pos_y, time, score_10, score_100, serie_id, guid),
        )


# List of targets
targets: list[InitTarget] = []

numberOfTarget_str = os.getenv("NumberOfTarget", "5")
numberOfTarget = int(numberOfTarget_str)

for target in range(numberOfTarget):
    targets.insert(target, InitTarget(target))
