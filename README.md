<img src="https://github.com/user-attachments/assets/a0171a72-e179-456a-873f-80e6a936193a" alt="logo" width="75"/>

<section>
  <div>
    <h1>Instagram Saved Posts Cleaner</h1>
    <p align="justify">
      This CLI tool was developed to inventory, protect, and gradually unsave <b>Instagram</b> posts using a local <b>SQLite</b> database and browser automation via <b>Playwright</b>. It ingests data from a Meta account export, enforces strict protection rules for kept collections and pinned posts, and runs conservative cleanup batches from Windows.
    </p>
    <p align="justify">
      All state, browser sessions, exports, backups, and logs stay local under <code>data/</code>. Pending items are filtered before execution so posts belonging to protected collections (<code>keep = 1</code>) or standalone <code>pinned_posts</code> are excluded from removal.
    </p>
    <p align="justify">
      Automated recurring runs are supported through a PowerShell wrapper with online SQLite backups, startup jitter, a 6-hour cooldown, leak auditing, and Windows Task Scheduler integration.
    </p>
  </div>

  <div>
    <h2>Technologies</h2>
    <h4>Runtime &amp; Automation</h4>
    <ul>
      <li>Python 3.14</li>
      <li>Playwright (Chromium persistent context)</li>
    </ul>
    <h4>Storage &amp; Data</h4>
    <ul>
      <li>SQLite (<code>data/ig_saves.db</code>)</li>
      <li>CSV / JSON export &amp; import</li>
    </ul>
    <h4>Tooling &amp; Scheduling</h4>
    <ul>
      <li>uv</li>
      <li>PowerShell (Windows Task Scheduler)</li>
      <li>Git / GitHub</li>
    </ul>
  </div>

  <div>
    <h2>Services Used</h2>
    <ul>
      <li>GitHub</li>
    </ul>
  </div>

  <div>
    <h2>Getting Started</h2>
    <p align="justify">
      Clone the repository:

  ```bash
  git clone [https://github.com/your-username/saved_posts_cleaner.git](https://github.com/your-username/saved_posts_cleaner.git)
  cd saved_posts_cleaner
  ```
  </p>

  <h4>Setup with uv</h4>
  <p align="justify">
    Sync dependencies and install Chromium for Playwright:

  ```bash
  uv sync
  uv run playwright install chromium
  ```
  </p>

  <h4>Meta Export &amp; Initial Login</h4>
  <p align="justify">
    Place your Meta export files under <code>data/meta_export/saved/</code> (<code>saved_posts.json</code> and <code>saved_collections.json</code>), inspect them, and ingest them into SQLite:

  ```bash
  uv run python main.py inspect
  uv run python main.py ingest
  ```
  </p>

  <p align="justify">
    Authenticate manually once in the persistent browser profile (<code>data/browser_profile/</code>):

  ```bash
  uv run python -c "from src.browser_worker import login_only; login_only()"
  ```
  </p>

  <h4>Inventory, Protections &amp; Dry Runs</h4>
  <p align="justify">
    Protect collections and standalone posts before running any removal batch:

  ```bash
  uv run python main.py stats
  uv run python main.py keep-col "Python" 1
  uv run python main.py pin "[https://www.instagram.com/p/B_PmVLXBPCC/](https://www.instagram.com/p/B_PmVLXBPCC/)" --reason "keep"
  uv run python main.py dry-run --limit 20 --order desc
  ```
  </p>

  <h4>Audit &amp; Scheduled Cleanup</h4>
  <p align="justify">
    Run the leak audit and execute the PowerShell cleanup script (with <code>-SkipJitter</code> for manual testing):

  ```bash
  uv run python -m scripts.check_leaks
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\run_recurring_cleanup.ps1" -SkipJitter -Limit 5
  ```
  </p>
  </div>

  <div>
    <h2>Features</h2>
    <p>The main features of the project are:</p>
    <ul>
      <li>Meta Export Ingestion: Parses <code>saved_posts.json</code> and <code>saved_collections.json</code> into SQLite while normalizing post keys.</li>
      <li>Protection Rules: Excludes kept collections and pinned posts from removal queries and exports, with reconciliation on <code>keep-col</code>.</li>
      <li>CLI Workflows: Supports <code>inspect</code>, <code>ingest</code>, <code>pin</code>, <code>keep-col</code>, <code>stats</code>, <code>dry-run</code>, <code>export-queue</code>, and <code>mark-status</code>.</li>
      <li>Playwright Worker: Uses a persistent profile, EN-US/PT-BR UI selectors, randomized delays, rate-limit/login-wall detection, and abort after 5 consecutive errors.</li>
      <li>Safe Scheduling: Backs up SQLite online, enforces a 6-hour cooldown (<code>.last_run</code>) and startup jitter, writes logs to <code>data/logs/</code>, and audits zero leaks.</li>
    </ul>
  </div>

  <div>
    <h2>Authors</h2>
    <ul>
      <li>Eliezer Bergamo</li>
    </ul>
  </div>

  <div>
    <h2>Versioning</h2>
    <p>1.0.0</p>
  </div>

  <footer>
    <p align="center">All rights reserved &copy; Eliezer Bergamo</p>
  </footer>
</section>
