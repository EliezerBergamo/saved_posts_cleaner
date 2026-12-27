import json
from src.config import DEFAULT_SAVED_DIR

SAVED_DIR = DEFAULT_SAVED_DIR


def inspect_json(filename: str) -> None:
    """Print basic size, structure, and a sample entry from a Meta export JSON file."""
    path = SAVED_DIR / filename
    size_kb = float(path.stat().st_size) / 1024.0
    print(f"\n=== {filename} ({size_kb:.1f} KB) ===")
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)

    if isinstance(data, dict):
        print("Top-tier keys:", list(data.keys()))
        first_key = next(iter(data))
        sample = data[first_key]
        if isinstance(sample, list) and sample:
            print(f"Total in '{first_key}': {len(sample)}")
            print("Example [0]:", json.dumps(sample[0], ensure_ascii=False, indent=2)[:1200])
    elif isinstance(data, list):
        print(f"List with {len(data)} items")
        if data:
            print("Example [0]:", json.dumps(data[0], ensure_ascii=False, indent=2)[:1200])


if __name__ == "__main__":
    for name in ("saved_posts.json", "saved_collections.json"):
        if (SAVED_DIR / name).exists():
            inspect_json(name)