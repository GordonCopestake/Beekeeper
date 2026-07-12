import re
from datetime import date

ACTIONS = {
    "added_super", "removed_super", "added_queen_excluder",
    "removed_queen_excluder", "swapped_frames", "added_frames",
}
OBSERVATIONS = ("eggs_seen", "brood_seen", "queen_seen", "queen_cells", "swarmed", "queenless")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_name(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter a hive name.")
    value = value.strip()
    if len(value) > 100:
        raise ValueError("Hive names must be 100 characters or fewer.")
    return value


def clean_inspection(data: dict, partial: bool = False) -> dict:
    out = {}
    if not partial or "inspection_date" in data:
        value = data.get("inspection_date")
        if not isinstance(value, str) or not ISO_DATE.match(value):
            raise ValueError("Use a valid date in YYYY-MM-DD format.")
        try: date.fromisoformat(value)
        except ValueError as exc: raise ValueError("Use a valid calendar date.") from exc
        out["inspection_date"] = value
    for key in OBSERVATIONS:
        if not partial or key in data:
            value = data.get(key, False)
            if not isinstance(value, bool): raise ValueError(f"{key} must be true or false.")
            out[key] = value
    if not partial or "actions" in data:
        actions = data.get("actions", [])
        if not isinstance(actions, list) or any(a not in ACTIONS for a in actions):
            raise ValueError("One or more actions are invalid.")
        out["actions"] = list(dict.fromkeys(actions))
    if not partial or "notes" in data:
        notes = data.get("notes", "")
        if not isinstance(notes, str) or len(notes) > 10000: raise ValueError("Notes must be 10,000 characters or fewer.")
        out["notes"] = notes
    return out

