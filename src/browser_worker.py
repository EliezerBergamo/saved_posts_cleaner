import random
import sqlite3
import time
from playwright.sync_api import sync_playwright
from src.config import DEFAULT_PROFILE_DIR
from src.db import (
    STATUS_ERROR,
    STATUS_PENDING,
    STATUS_REMOVED,
    get_conn,
    init_db,
)

PROFILE_DIR = DEFAULT_PROFILE_DIR


def _protected_pending_rows(
    conn: sqlite3.Connection, limit: int, order: str
) -> list[tuple[str, str]]:
    """Fetch pending posts excluding pinned items and protected collections."""
    order_sql = "ASC" if order == "asc" else "DESC"
    return conn.execute(
        f"""
        SELECT post_key, url
        FROM posts
        WHERE status = ?
          AND saved_at > 0
          AND post_key NOT IN (SELECT post_key FROM pinned_posts)
          AND post_key NOT IN (
              SELECT DISTINCT pc.post_key
              FROM post_collections pc
              JOIN collections c ON c.name = pc.collection_name
              WHERE c.keep = 1
          )
        ORDER BY saved_at {order_sql}
        LIMIT ?
        """,
        (STATUS_PENDING, limit),
    ).fetchall()


def _find_remove_button(page):
    """Locate the visible bookmark/remove control across English and Portuguese UI labels."""
    selectors = [
        'svg[aria-label="Remove"]',
        'svg[aria-label="Remover"]',
        'button:has(svg[aria-label="Remove"])',
        'button:has(svg[aria-label="Remover"])',
    ]
    for selector in selectors:
        locator = page.locator(selector).first
        if locator.count() > 0 and locator.is_visible():
            return locator
    return None


def _is_already_unsaved(page) -> bool:
    """Return True if the post already shows the unsaved bookmark icon."""
    selectors = [
        'svg[aria-label="Save"]',
        'svg[aria-label="Salvar"]',
    ]
    for selector in selectors:
        locator = page.locator(selector).first
        if locator.count() > 0 and locator.is_visible():
            return True
    return False


def _is_rate_limited(page) -> bool:
    """Detect login redirects, checkpoints, or temporary action blocks."""
    content = (page.content() or "").lower()
    signals = (
        "try again later",
        "tente novamente mais tarde",
        "we restrict certain activity",
        "restringimos determinadas atividades",
        "/accounts/login",
    )
    if "/accounts/login" in page.url.lower():
        return True
    return any(signal in content for signal in signals)


def login_only() -> None:
    """Open a persistent Chromium profile for manual Instagram login and 2FA."""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto("https://www.instagram.com/", wait_until="domcontentloaded")
        input("Log in manually in the browser, then press ENTER to save the session...")
        context.close()


def run_batch(
    limit: int = 20,
    order: str = "desc",
    min_delay: float = 4.0,
    max_delay: float = 9.0,
) -> None:
    """Unsave a bounded batch of unprotected pending posts using Playwright."""
    conn = get_conn()
    init_db(conn)
    rows = _protected_pending_rows(conn, limit=limit, order=order)
    if not rows:
        print("No pending items found.")
        conn.close()
        return

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    consecutive_errors = 0

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
        )
        page = context.pages[0] if context.pages else context.new_page()

        try:
            for idx, (post_key, url) in enumerate(rows, start=1):
                print(f"[{idx}/{len(rows)}] Opening {post_key} -> {url}")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(random.randint(2500, 4500))

                    if _is_rate_limited(page):
                        print("Login wall or rate limit detected. Stopping batch safely.")
                        break

                    remove_btn = _find_remove_button(page)
                    if remove_btn is not None:
                        remove_btn.click()
                        page.wait_for_timeout(random.randint(1200, 2200))
                        conn.execute(
                            "UPDATE posts SET status = ?, attempts = attempts + 1, last_error = NULL WHERE post_key = ?",
                            (STATUS_REMOVED, post_key),
                        )
                        conn.commit()
                        consecutive_errors = 0
                        print(f"  -> Removed from saved: {post_key}")
                    elif _is_already_unsaved(page):
                        conn.execute(
                            "UPDATE posts SET status = ?, attempts = attempts + 1, last_error = NULL WHERE post_key = ?",
                            (STATUS_REMOVED, post_key),
                        )
                        conn.commit()
                        consecutive_errors = 0
                        print(f"  -> Already unsaved: {post_key}")
                    else:
                        conn.execute(
                            "UPDATE posts SET status = ?, attempts = attempts + 1, last_error = ? WHERE post_key = ?",
                            (STATUS_ERROR, "save_button_not_found", post_key),
                        )
                        conn.commit()
                        consecutive_errors += 1
                        print(f"  -> Button not found (marked as error): {post_key}")

                except Exception as exc:
                    conn.execute(
                        "UPDATE posts SET status = ?, attempts = attempts + 1, last_error = ? WHERE post_key = ?",
                        (STATUS_ERROR, str(exc)[:300], post_key),
                    )
                    conn.commit()
                    consecutive_errors += 1
                    print(f"  -> Error on {post_key}: {exc}")

                if consecutive_errors >= 5:
                    print("5 consecutive errors. Aborting batch for inspection.")
                    break

                if idx < len(rows):
                    wait_seconds = random.uniform(min_delay, max_delay)
                    time.sleep(wait_seconds)
        finally:
            context.close()
            conn.close()