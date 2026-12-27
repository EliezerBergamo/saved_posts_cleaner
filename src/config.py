from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

DEFAULT_DB_PATH = DATA_DIR / "ig_saves.db"
DEFAULT_SAVED_DIR = DATA_DIR / "meta_export" / "saved"
DEFAULT_PROFILE_DIR = DATA_DIR / "browser_profile"
DEFAULT_QUEUE_DIR = DATA_DIR / "queues"