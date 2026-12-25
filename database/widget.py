"""Database operations for competition display widgets."""

import logging

import mariadb

from database.connection import _get_connection

logger = logging.getLogger(__name__)

DEFAULT_DELAY_SECONDS = 10
MIN_DELAY_SECONDS = 3
MAX_DELAY_SECONDS = 120
MAX_SLIDES = 20
MAX_TEXT_LENGTH = 10_000
SLIDE_TYPES = {"leaderboard", "image", "text"}


def get_competition_widget(competition_id: int) -> dict:
    """Return a competition's widget settings and ordered slides."""
    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT enabled, delay_seconds "
                "FROM competition_slideshow_settings WHERE competition_id = ?",
                (competition_id,),
            )
            settings = cursor.fetchone()
            cursor.execute(
                "SELECT s.id, s.slide_type, s.category_id, s.content, "
                "s.image_path, c.name "
                "FROM competition_slideshow_slides s "
                "LEFT JOIN competition_categories c ON c.id = s.category_id "
                "WHERE s.competition_id = ? ORDER BY s.slide_order, s.id",
                (competition_id,),
            )
            slides = [
                {
                    "id": row[0],
                    "type": row[1],
                    "category_id": row[2],
                    "content": row[3],
                    "image_path": row[4],
                    "category_name": row[5],
                }
                for row in cursor.fetchall()
            ]
        return {
            "enabled": bool(settings[0]) if settings else False,
            "delay_seconds": settings[1] if settings else DEFAULT_DELAY_SECONDS,
            "slides": slides,
        }
    except mariadb.Error:
        logger.exception("DB reading error (get_competition_widget)")
        raise
    finally:
        if conn:
            conn.close()


def save_competition_widget(
    competition_id: int,
    enabled: bool,
    delay_seconds: int,
    slides: list[dict],
) -> bool:
    """Atomically replace a competition's widget settings and ordered slides."""
    if (
        not MIN_DELAY_SECONDS <= delay_seconds <= MAX_DELAY_SECONDS
        or len(slides) > MAX_SLIDES
        or (enabled and not slides)
    ):
        return False

    conn: mariadb.Connection | None = None
    try:
        conn = _get_connection()
        with conn.cursor() as cursor:
            for slide in slides:
                slide_type = slide.get("type")
                category_id = slide.get("category_id")
                content = slide.get("content")
                image_path = slide.get("image_path")
                if slide_type not in SLIDE_TYPES:
                    conn.rollback()
                    return False
                if slide_type == "leaderboard":
                    if category_id is None:
                        conn.rollback()
                        return False
                    cursor.execute(
                        "SELECT 1 FROM competition_categories "
                        "WHERE id = ? AND competition_id = ?",
                        (category_id, competition_id),
                    )
                    if cursor.fetchone() is None:
                        conn.rollback()
                        return False
                elif category_id is not None:
                    conn.rollback()
                    return False
                if slide_type == "text" and (
                    not isinstance(content, str)
                    or not content.strip()
                    or len(content) > MAX_TEXT_LENGTH
                ):
                    conn.rollback()
                    return False
                if slide_type == "image" and not image_path:
                    conn.rollback()
                    return False

            cursor.execute(
                "INSERT INTO competition_slideshow_settings "
                "(competition_id, enabled, delay_seconds) VALUES (?, ?, ?) "
                "ON DUPLICATE KEY UPDATE enabled = VALUES(enabled), "
                "delay_seconds = VALUES(delay_seconds)",
                (competition_id, int(enabled), delay_seconds),
            )
            cursor.execute(
                "DELETE FROM competition_slideshow_slides WHERE competition_id = ?",
                (competition_id,),
            )
            for index, slide in enumerate(slides):
                cursor.execute(
                    "INSERT INTO competition_slideshow_slides "
                    "(competition_id, slide_order, slide_type, category_id, "
                    "content, image_path) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        competition_id,
                        index,
                        slide["type"],
                        slide.get("category_id"),
                        slide.get("content"),
                        slide.get("image_path"),
                    ),
                )
        conn.commit()
        return True
    except mariadb.Error:
        logger.exception("DB writing error (save_competition_widget)")
        if conn:
            conn.rollback()
        return False
    finally:
        if conn:
            conn.close()
