import logging

import mariadb

from database.connection import _get_connection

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
