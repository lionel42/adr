"""QuickStart entries: pairs of substances offered on the QA page."""

import logging

import yaml
from sqlmodel import Session, select

from .config import settings
from .models import QuickStartEntry, Substance

logger = logging.getLogger(__name__)


def load_quickstart_entries(db: Session) -> list[dict[str, str]]:
    rows = db.scalars(select(QuickStartEntry)).all()
    if not rows:
        return []

    substance_map = {
        item.id: item.name.strip()
        for item in db.scalars(select(Substance)).all()
        if item.id is not None and item.name
    }

    return [
        {
            "substance1": substance_map[item.substance_id1],
            "substance2": substance_map[item.substance_id2],
        }
        for item in rows
        if item.substance_id1 in substance_map and item.substance_id2 in substance_map
    ]


def ensure_quickstart_defaults(db: Session) -> int:
    defaults = _load_quickstart_defaults_from_yaml()
    if not defaults:
        return 0

    # Substance names are case-sensitive (see SUBSTANCE_NAME_TYPE)
    substance_by_name = {
        item.name.strip(): item
        for item in db.scalars(select(Substance)).all()
        if item.name and item.id is not None
    }
    existing_pairs = {
        (item.substance_id1, item.substance_id2)
        for item in db.scalars(select(QuickStartEntry)).all()
        if item.substance_id1 is not None and item.substance_id2 is not None
    }

    inserted = 0
    changed = False

    for substance1, substance2 in defaults:
        left = substance_by_name.get(substance1)
        if left is None:
            left = Substance(name=substance1)
            db.add(left)
            db.flush()
            substance_by_name[substance1] = left
            changed = True

        right = substance_by_name.get(substance2)
        if right is None:
            right = Substance(name=substance2)
            db.add(right)
            db.flush()
            substance_by_name[substance2] = right
            changed = True

        left_id = left.id
        right_id = right.id
        if left_id is None or right_id is None:
            continue

        pair = (left_id, right_id)
        if pair in existing_pairs:
            continue

        db.add(QuickStartEntry(substance_id1=left_id, substance_id2=right_id))
        existing_pairs.add(pair)
        inserted += 1
        changed = True

    if changed:
        db.commit()

    return inserted


def _load_quickstart_defaults_from_yaml() -> list[tuple[str, str]]:
    path = settings.quickstart_defaults_path
    if not path.exists():
        return []

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as ex:
        logger.warning("Could not read quickstart defaults YAML at %s: %s", path, ex)
        return []

    if raw is None:
        return []

    if not isinstance(raw, dict):
        logger.warning(
            "Quickstart defaults YAML must be a mapping of substance -> related list. Path: %s",
            path,
        )
        return []

    output: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for left_raw, right_values in raw.items():
        left = str(left_raw).strip()
        if not left:
            continue
        candidates = right_values if isinstance(right_values, list) else [right_values]
        for right_raw in candidates:
            right = str(right_raw).strip() if right_raw is not None else ""
            if not right:
                continue
            key = (left, right)
            if key in seen:
                continue
            seen.add(key)
            output.append((left, right))

    return output
