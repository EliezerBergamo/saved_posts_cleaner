import sqlite3
import time
from pathlib import Path
from src.config import DEFAULT_DB_PATH

STATUS_PENDING = "pending"
STATUS_PROTECTED = "protected"
STATUS_REMOVED = "removed"
STATUS_ERROR = "error"


def get_conn(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables and indexes if they do not exist."""
    conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS posts (
            post_key TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            author TEXT,
            saved_at INTEGER DEFAULT 0,
            status TEXT DEFAULT '{STATUS_PENDING}',
            attempts INTEGER DEFAULT 0,
            last_error TEXT
        );

        CREATE TABLE IF NOT EXISTS collections (
            name TEXT PRIMARY KEY,
            keep INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS post_collections (
            post_key TEXT NOT NULL,
            collection_name TEXT NOT NULL,
            PRIMARY KEY (post_key, collection_name),
            FOREIGN KEY (post_key) REFERENCES posts(post_key) ON DELETE CASCADE,
            FOREIGN KEY (collection_name) REFERENCES collections(name) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS pinned_posts (
            post_key TEXT PRIMARY KEY,
            reason TEXT,
            pinned_at INTEGER DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_posts_status_saved_at
            ON posts(status, saved_at DESC);
    """)
    conn.commit()


def pin_post(conn: sqlite3.Connection, url_or_key: str, reason: str = "manual") -> str:
    """Pin a single post by URL or normalized key so it stays protected."""
    key = normalize_post_key(url_or_key)
    now_ts = int(time.time())
    conn.execute(
        """
        INSERT INTO pinned_posts (post_key, reason, pinned_at)
        VALUES (?, ?, ?)
        ON CONFLICT(post_key) DO UPDATE SET
            reason = excluded.reason,
            pinned_at = excluded.pinned_at
        """,
        (key, reason, now_ts),
    )
    conn.commit()
    return key


def set_collection_keep(conn: sqlite3.Connection, name: str, keep: bool) -> None:
    """Toggle whether a collection is protected from deletion."""
    conn.execute(
        "UPDATE collections SET keep = ? WHERE name = ?",
        (1 if keep else 0, name),
    )
    conn.commit()


def apply_protections(conn: sqlite3.Connection) -> None:
    """Mark pending posts belonging to pinned items or kept collections as protected."""
    conn.execute(
        """
        UPDATE posts
        SET status = ?
        WHERE status = ?
          AND (
              post_key IN (SELECT post_key FROM pinned_posts)
              OR post_key IN (
                  SELECT DISTINCT pc.post_key
                  FROM post_collections pc
                  JOIN collections c ON c.name = pc.collection_name
                  WHERE c.keep = 1
              )
          )
        """,
        (STATUS_PROTECTED, STATUS_PENDING),
    )
    conn.commit()


def inventory_summary(conn: sqlite3.Connection) -> dict:
    """Return aggregate counts and collection protection status."""
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = ? THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = ? THEN 1 ELSE 0 END), 0) AS protected,
            COALESCE(SUM(CASE WHEN status = ? THEN 1 ELSE 0 END), 0) AS removed,
            COALESCE(SUM(CASE WHEN status = ? THEN 1 ELSE 0 END), 0) AS errors
        FROM posts
        """,
        (STATUS_PENDING, STATUS_PROTECTED, STATUS_REMOVED, STATUS_ERROR),
    ).fetchone()

    pinned_count = conn.execute("SELECT COUNT(*) FROM pinned_posts").fetchone()[0]
    collections = conn.execute(
        """
        SELECT c.name, c.keep, COUNT(pc.post_key) AS item_count
        FROM collections c
        LEFT JOIN post_collections pc ON pc.collection_name = c.name
        GROUP BY c.name, c.keep
        ORDER BY item_count DESC
        """
    ).fetchall()

    return {
        "known_total": row[0],
        "pending": row[1],
        "protected": row[2],
        "removed": row[3],
        "errors": row[4],
        "estimated_remaining": row[0] - row[3],
        "pinned_standalone": pinned_count,
        "collections": [
            {"name": name, "keep": bool(keep), "count": item_count}
            for name, keep, item_count in collections
        ],
    }


def normalize_post_key(url_or_key: str) -> str:
    """Normalize an Instagram URL or shortcode path into `<type>/<shortcode>`."""
    cleaned = url_or_key.strip().split("?")[0].rstrip("/")
    for prefix in (
        "https://www.instagram.com/",
        "http://www.instagram.com/",
        "https://instagram.com/",
    ):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break
    parts = [part for part in cleaned.split("/") if part]
    if len(parts) >= 2 and parts[0] in ("p", "reel", "tv"):
        return f"{parts[0]}/{parts[1]}"
    return cleaned