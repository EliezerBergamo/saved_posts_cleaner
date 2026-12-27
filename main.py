import argparse
import csv
import json
import pprint
import sqlite3
from pathlib import Path

from src.config import DEFAULT_QUEUE_DIR
from src.db import (
    STATUS_ERROR,
    STATUS_PENDING,
    STATUS_PROTECTED,
    STATUS_REMOVED,
    apply_protections,
    get_conn,
    init_db,
    inventory_summary,
    normalize_post_key,
    pin_post,
    set_collection_keep,
)
from src.ingest import SAVED_DIR, ingest_collections, ingest_saved_posts
from src.inspect_export import inspect_json

QUEUE_DIR = DEFAULT_QUEUE_DIR
ALLOWED_MARK_STATUSES = {STATUS_PENDING, STATUS_REMOVED, STATUS_ERROR}


def _protected_filter_sql() -> str:
    """SQL predicate matching rows eligible for removal outside protected sets."""
    return """
        status = ?
        AND post_key NOT IN (SELECT post_key FROM pinned_posts)
        AND post_key NOT IN (
            SELECT DISTINCT pc.post_key
            FROM post_collections pc
            JOIN collections c ON c.name = pc.collection_name
            WHERE c.keep = 1
        )
    """


def cmd_inspect(_: argparse.Namespace) -> None:
    """Inspect available Meta export JSON files."""
    for name in ("saved_posts.json", "saved_collections.json"):
        if (SAVED_DIR / name).exists():
            inspect_json(name)


def cmd_ingest(_: argparse.Namespace) -> None:
    """Import saved posts and collections into SQLite and apply protection rules."""
    conn = get_conn()
    try:
        init_db(conn)
        posts_path = SAVED_DIR / "saved_posts.json"
        cols_path = SAVED_DIR / "saved_collections.json"

        posts_count = ingest_saved_posts(conn, posts_path) if posts_path.exists() else 0
        cols_count, links_count = (
            ingest_collections(conn, cols_path) if cols_path.exists() else (0, 0)
        )

        apply_protections(conn)
        stats = inventory_summary(conn)
        print(
            f"Imported/updated: {posts_count} posts | {cols_count} collections | {links_count} links"
        )
        pprint.pprint(stats)
    finally:
        conn.close()


def cmd_pin(args: argparse.Namespace) -> None:
    """Pin a post URL or key in `pinned_posts`."""
    conn = get_conn()
    try:
        init_db(conn)
        key = pin_post(conn, args.target, reason=args.reason)
        apply_protections(conn)
        print(f"Pinned: {key} (reason: {args.reason})")
        pprint.pprint(inventory_summary(conn))
    finally:
        conn.close()


def cmd_keep_col(args: argparse.Namespace) -> None:
    """Update the `keep` flag for a collection and reconcile protected statuses."""
    keep_bool = args.keep.lower() in ("1", "true", "yes")
    conn = get_conn()
    try:
        init_db(conn)
        set_collection_keep(conn, args.name, keep_bool)
        if not keep_bool:
            # Revert only protected items no longer kept by a collection or pin.
            conn.execute(
                """
                UPDATE posts
                SET status = ?
                WHERE status = ?
                  AND post_key NOT IN (SELECT post_key FROM pinned_posts)
                  AND post_key NOT IN (
                      SELECT DISTINCT pc.post_key
                      FROM post_collections pc
                      JOIN collections c ON c.name = pc.collection_name
                      WHERE c.keep = 1
                  )
                """,
                (STATUS_PENDING, STATUS_PROTECTED),
            )
            conn.commit()
        apply_protections(conn)
        print(f"Collection '{args.name}' -> keep={keep_bool}")
        pprint.pprint(inventory_summary(conn))
    finally:
        conn.close()


def cmd_stats(_: argparse.Namespace) -> None:
    """Print inventory summary and per-status post counts."""
    conn = get_conn()
    try:
        init_db(conn)
        stats = inventory_summary(conn)
        pprint.pprint(stats)
        rows = conn.execute(
            "SELECT status, COUNT(*) FROM posts GROUP BY status ORDER BY COUNT(*) DESC"
        ).fetchall()
        print("By status:", rows)
    finally:
        conn.close()


def cmd_dry_run(args: argparse.Namespace) -> None:
    """Preview upcoming pending posts eligible for removal without mutating state."""
    order_sql = "ASC" if args.order == "asc" else "DESC"
    conn = get_conn()
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        rows = conn.execute(
            f"""
            SELECT post_key, url, author, saved_at
            FROM posts
            WHERE {_protected_filter_sql()}
              AND saved_at > 0
            ORDER BY saved_at {order_sql}
            LIMIT ?
            """,
            (STATUS_PENDING, args.limit),
        ).fetchall()

        total_pending = conn.execute(
            f"SELECT COUNT(*) FROM posts WHERE {_protected_filter_sql()}",
            (STATUS_PENDING,),
        ).fetchone()[0]

        print(
            f"[DRY-RUN] Total pending for removal: {total_pending} | Showing {len(rows)} ({args.order}):"
        )
        for idx, row in enumerate(rows, start=1):
            print(
                f"{idx:02d}. {row['post_key']} | saved_at={row['saved_at']} | author={row['author'] or '-'} | {row['url']}"
            )
    finally:
        conn.close()


def cmd_export_queue(args: argparse.Namespace) -> None:
    """Export a guarded batch of pending posts to CSV or JSON."""
    order_sql = "ASC" if args.order == "asc" else "DESC"
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    out_path = (
        Path(args.out)
        if args.out
        else QUEUE_DIR / f"queue_{args.order}_{args.limit}.{args.format}"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    conn = get_conn()
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        rows = conn.execute(
            f"""
            SELECT post_key, url, author, saved_at, attempts
            FROM posts
            WHERE {_protected_filter_sql()}
              AND saved_at > 0
            ORDER BY saved_at {order_sql}
            LIMIT ?
            """,
            (STATUS_PENDING, args.limit),
        ).fetchall()

        payload = [dict(row) for row in rows]
        if args.format == "json":
            out_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        else:
            with out_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=["post_key", "url", "author", "saved_at", "attempts"]
                )
                writer.writeheader()
                writer.writerows(payload)

        print(f"Exported {len(payload)} items to {out_path}")
    finally:
        conn.close()


def _load_targets(args: argparse.Namespace) -> list[str]:
    """Load post keys/URLs from `--file` (CSV, JSON, or TXT) or positional args."""
    if args.file:
        path = Path(args.file)
        if not path.exists():
            raise SystemExit(f"File not found: {path}")
        suffix = path.suffix.lower()
        if suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            return [str(item["post_key"]).strip() for item in data if item.get("post_key")]
        if suffix == ".csv":
            with path.open("r", newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    raise SystemExit(f"CSV file has no header row: {path}")
                normalized_fields = {
                    name.strip().lower(): name for name in reader.fieldnames if name
                }
                key_col = normalized_fields.get("post_key")
                if not key_col:
                    raise SystemExit(
                        f"CSV file missing required 'post_key' column: {path}"
                    )
                return [
                    str(row[key_col]).strip()
                    for row in reader
                    if row.get(key_col) and str(row[key_col]).strip()
                ]
        return [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    if args.targets:
        return args.targets
    raise SystemExit("Provide --file or at least one post_key/URL.")


def cmd_mark_status(args: argparse.Namespace) -> None:
    """Update status for a list or file of posts while respecting protection flags."""
    if args.status not in ALLOWED_MARK_STATUSES:
        raise SystemExit(
            f"Invalid status: {args.status}. Allowed: {sorted(ALLOWED_MARK_STATUSES)}"
        )

    raw_targets = _load_targets(args)
    conn = get_conn()
    updated = 0
    skipped_protected = 0
    missing = 0
    try:
        init_db(conn)
        for raw in raw_targets:
            key = normalize_post_key(raw)
            current = conn.execute(
                "SELECT status FROM posts WHERE post_key = ?",
                (key,),
            ).fetchone()
            if not current:
                missing += 1
                continue
            if current[0] == STATUS_PROTECTED and not args.force_protected:
                skipped_protected += 1
                continue

            inc_attempts = 1 if args.status in (STATUS_REMOVED, STATUS_ERROR) else 0
            error_msg = args.error if args.status == STATUS_ERROR else None
            conn.execute(
                """
                UPDATE posts
                SET status = ?,
                    attempts = attempts + ?,
                    last_error = ?
                WHERE post_key = ?
                """,
                (args.status, inc_attempts, error_msg, key),
            )
            updated += 1
        conn.commit()
        print(
            f"Updated: {updated} | Skipped (protected): {skipped_protected} | Missing: {missing}"
        )
        pprint.pprint(inventory_summary(conn))
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Instagram saved posts inventory CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="Inspect Meta export JSON files")
    p_inspect.set_defaults(func=cmd_inspect)

    p_ingest = sub.add_parser("ingest", help="Import/update posts and collections in SQLite")
    p_ingest.set_defaults(func=cmd_ingest)

    p_pin = sub.add_parser("pin", help="Pin a standalone post in pinned_posts")
    p_pin.add_argument("target", help="URL or key (e.g., p/B_PmVLXBPCC)")
    p_pin.add_argument("--reason", default="manual", help="Reason for pinning")
    p_pin.set_defaults(func=cmd_pin)

    p_keep = sub.add_parser("keep-col", help="Set keep=1/0 for a collection")
    p_keep.add_argument("name", help="Exact collection name")
    p_keep.add_argument(
        "keep", choices=["1", "0", "true", "false", "yes", "no"], help="Keep collection or not"
    )
    p_keep.set_defaults(func=cmd_keep_col)

    p_stats = sub.add_parser("stats", help="Show inventory summary")
    p_stats.set_defaults(func=cmd_stats)

    p_dry = sub.add_parser(
        "dry-run", help="Preview next pending items without modifying the database"
    )
    p_dry.add_argument("--limit", type=int, default=10, help="Number of items to display")
    p_dry.add_argument(
        "--order", choices=["desc", "asc"], default="desc", help="Sort order by saved_at"
    )
    p_dry.set_defaults(func=cmd_dry_run)

    p_export = sub.add_parser(
        "export-queue", help="Export guarded batch of pending posts"
    )
    p_export.add_argument("--limit", type=int, default=250, help="Batch size")
    p_export.add_argument(
        "--order", choices=["desc", "asc"], default="desc", help="Sort order by saved_at"
    )
    p_export.add_argument(
        "--format", choices=["csv", "json"], default="csv", help="Output format"
    )
    p_export.add_argument("--out", help="Custom output file path")
    p_export.set_defaults(func=cmd_export_queue)

    p_mark = sub.add_parser(
        "mark-status", help="Update status for a batch or list of posts"
    )
    p_mark.add_argument("targets", nargs="*", help="Keys or URLs (optional with --file)")
    p_mark.add_argument("--file", help="CSV, JSON, or TXT file containing post_key")
    p_mark.add_argument(
        "--status",
        required=True,
        choices=["pending", "removed", "error"],
        help="Target status",
    )
    p_mark.add_argument("--error", help="Error message (when --status error)")
    p_mark.add_argument(
        "--force-protected",
        action="store_true",
        help="Allow modifying protected items",
    )
    p_mark.set_defaults(func=cmd_mark_status)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()