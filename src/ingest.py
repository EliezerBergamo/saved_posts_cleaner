import json
from pathlib import Path
from typing import Any
from src.config import DEFAULT_SAVED_DIR
from src.db import get_conn, init_db, inventory_summary, normalize_post_key

SAVED_DIR = DEFAULT_SAVED_DIR


def _extract_label_map(label_values: list[dict[str, Any]]) -> dict[str, Any]:
    """Flatten Meta export `label_values` entries into a lookup dictionary."""
    extracted: dict[str, Any] = {}
    for entry in label_values or []:
        label = entry.get("label")
        if label and "value" in entry:
            extracted[label] = entry["value"]
        if "href" in entry and entry["href"] and "URL" not in extracted:
            extracted["URL"] = entry["href"]
    return extracted


def _find_username(node: Any) -> str | None:
    """Recursively locate a `Username` entry inside a Meta export node."""
    if isinstance(node, dict):
        if node.get("label") == "Username" and node.get("value"):
            return str(node["value"])
        for value in node.values():
            found = _find_username(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _find_username(item)
            if found:
                return found
    return None


def _collect_urls_recursive(node: Any, found: list[str]) -> None:
    """Recursively collect Instagram URLs from values and href fields."""
    if isinstance(node, dict):
        if (
            node.get("label") == "URL"
            and isinstance(node.get("value"), str)
            and "instagram.com" in node["value"]
        ):
            found.append(node["value"])
        if isinstance(node.get("href"), str) and "instagram.com" in node["href"]:
            found.append(node["href"])
        for value in node.values():
            _collect_urls_recursive(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_urls_recursive(item, found)


def ingest_saved_posts(conn, path: Path) -> int:
    """Upsert saved posts from `saved_posts.json` into SQLite."""
    data = json.loads(path.read_text(encoding="utf-8"))
    count = 0
    for item in data:
        saved_at = int(item.get("timestamp") or 0)
        labels = item.get("label_values") or []
        meta = _extract_label_map(labels)
        url = meta.get("URL") or ""
        if not url:
            urls: list[str] = []
            _collect_urls_recursive(labels, urls)
            url = urls[0] if urls else ""
        if not url:
            continue

        key = normalize_post_key(url)
        author = _find_username(labels)

        conn.execute(
            """
            INSERT INTO posts (post_key, url, author, saved_at, status)
            VALUES (?, ?, ?, ?, 'pending')
            ON CONFLICT(post_key) DO UPDATE SET
                url = COALESCE(NULLIF(excluded.url, ''), posts.url),
                author = COALESCE(excluded.author, posts.author),
                saved_at = CASE WHEN excluded.saved_at > 0 THEN excluded.saved_at ELSE posts.saved_at END
            """,
            (key, url, author, saved_at),
        )
        count += 1
    conn.commit()
    return count


def ingest_collections(conn, path: Path) -> tuple[int, int]:
    """Upsert collections and post-collection links from `saved_collections.json`."""
    data = json.loads(path.read_text(encoding="utf-8"))
    col_count = 0
    link_count = 0

    for col in data:
        labels = col.get("label_values") or []
        meta = _extract_label_map(labels)
        name = (meta.get("Name") or "").strip()
        if not name:
            continue

        conn.execute(
            "INSERT INTO collections (name, keep) VALUES (?, 0) ON CONFLICT(name) DO NOTHING",
            (name,),
        )
        col_count += 1

        urls: list[str] = []
        _collect_urls_recursive(labels, urls)
        for url in set(urls):
            key = normalize_post_key(url)
            conn.execute(
                """
                INSERT INTO posts (post_key, url, saved_at, status)
                VALUES (?, ?, 0, 'pending')
                ON CONFLICT(post_key) DO NOTHING
                """,
                (key, url),
            )
            conn.execute(
                """
                INSERT INTO post_collections (post_key, collection_name)
                VALUES (?, ?)
                ON CONFLICT(post_key, collection_name) DO NOTHING
                """,
                (key, name),
            )
            link_count += 1

    conn.commit()
    return col_count, link_count


def main() -> None:
    conn = get_conn()
    init_db(conn)

    posts_path = SAVED_DIR / "saved_posts.json"
    cols_path = SAVED_DIR / "saved_collections.json"

    n_posts = ingest_saved_posts(conn, posts_path) if posts_path.exists() else 0
    n_cols, n_links = ingest_collections(conn, cols_path) if cols_path.exists() else (0, 0)

    stats = inventory_summary(conn)
    print(f"Imported/updated: {n_posts} posts | {n_cols} collections | {n_links} links")
    print("Summary:", stats)


if __name__ == "__main__":
    main()