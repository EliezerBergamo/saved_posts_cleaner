import sys
from src.db import STATUS_PROTECTED, STATUS_REMOVED, get_conn, init_db


def main() -> int:
    """Verify zero overlap between removed posts and protected/pinned sets."""
    conn = get_conn()
    try:
        init_db(conn)

        protected_removed = conn.execute(
            """
            SELECT COUNT(*)
            FROM posts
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
            (STATUS_REMOVED,),
        ).fetchone()[0]

        kept_collection_removed = conn.execute(
            """
            SELECT COUNT(DISTINCT p.post_key)
            FROM posts p
            JOIN post_collections pc ON pc.post_key = p.post_key
            JOIN collections c ON c.name = pc.collection_name
            WHERE p.status = ? AND c.keep = 1
            """,
            (STATUS_REMOVED,),
        ).fetchone()[0]

        pinned_removed = conn.execute(
            """
            SELECT COUNT(DISTINCT p.post_key)
            FROM posts p
            JOIN pinned_posts pp ON pp.post_key = p.post_key
            WHERE p.status = ?
            """,
            (STATUS_REMOVED,),
        ).fetchone()[0]

        print(f"removed_in_protected_sets:   {protected_removed}")
        print(f"removed_in_kept_collections: {kept_collection_removed}")
        print(f"removed_in_pinned_posts:     {pinned_removed}")

        if protected_removed or kept_collection_removed or pinned_removed:
            print("LEAK DETECTED: aborting.")
            return 1

        print("OK: zero leaks across protected collections and pinned posts.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())