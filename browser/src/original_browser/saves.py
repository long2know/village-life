from contextlib import closing, contextmanager
import json
import os
import re
import secrets
import shutil
import sqlite3

from villagelife.persistence.legacy_import import LegacySaveImporter
from villagelife.persistence.legacy_launcher import _candidate
from villagelife.persistence.sqlite_store import SqliteSaveRepository


DB_NAME = "worlds.sqlite3"
STATE_NAME = "browser-state.json"
KEY_NAME = "browser-key"
KEY_FORMAT = re.compile(r"[0-9a-f]{64}")
VILLAGE_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


@contextmanager
def new_directory(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.mkdir(mode=0o700)
    try:
        yield path
    except BaseException:
        shutil.rmtree(path)
        raise


def write_state(state, mode, village=None):
    (state / STATE_NAME).write_text(json.dumps({"mode": mode, "village": village}), encoding="utf-8")
    descriptor = os.open(state / KEY_NAME, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(secrets.token_hex(32) + "\n")


def read_key(state):
    with (state / KEY_NAME).open(encoding="ascii") as stream:
        key = stream.read(66).strip()
    if not KEY_FORMAT.fullmatch(key):
        raise ValueError("Invalid browser access key file.")
    return key


def tutorial_checkpoint(save):
    record = save.get("userHash")
    checkpoint = record.get("activeSequence") if isinstance(record, dict) else None
    if type(checkpoint) is not int or not 0 <= checkpoint < 2**53:
        raise ValueError("The tutorial checkpoint is missing or invalid.")
    return checkpoint


def check_standalone(source):
    if not source.is_file():
        raise ValueError("Choose a standalone Revival SQLite backup.")
    for suffix in ("-wal", "-journal"):
        sidecar = source.with_name(source.name + suffix)
        if sidecar.exists() and sidecar.stat().st_size:
            raise ValueError("This database has a pending journal. Close the game and use a standalone backup.")


def normal_candidates(connection):
    return connection.execute("""
        SELECT v.village_id
        FROM villages AS v
        WHERE json_type(v.payload_json, '$.originalSave.normal.world.entities') = 'array'
          AND json_extract(v.payload_json, '$.originalSave.normal.schemaVersion') IN (2, 3)
          AND EXISTS (SELECT 1 FROM original_client_devices AS d WHERE d.village_id = v.village_id)
        ORDER BY v.created_at, v.village_id
        """).fetchall()


def copy_backup(source, destination, selection):
    check_standalone(source)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as original:
        original.execute("PRAGMA trusted_schema=OFF")
        if original.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("The original backup did not pass SQLite's integrity check.")
        villages = [row[0] for row in normal_candidates(original)]
        if selection is None and len(villages) != 1:
            if not villages:
                raise ValueError("This Revival version can select a SQLite backup only after a village world exists.")
            choices = ", ".join(str(v) for v in villages if isinstance(v, str) and VILLAGE_ID.fullmatch(v))
            raise ValueError(f"Select a village with --village. Available IDs: {choices or 'unrecognized IDs'}.")
        chosen = selection if selection is not None else villages[0]
        if chosen not in villages:
            raise ValueError("The selected village is not a bound post-tutorial Revival save.")
        with closing(sqlite3.connect(destination)) as copy:
            original.backup(copy)
    check_standalone(source)
    return chosen


def copy_legacy(source, destination, selection):
    if selection is not None and not KEY_FORMAT.fullmatch(selection):
        raise ValueError("Use the selected legacy profile's 64-hex filename stem.")
    pairs = []
    for path in source.glob("*.json"):
        key = path.stem
        if not KEY_FORMAT.fullmatch(key) or selection not in {None, key}:
            continue
        save = source / f"{key}.tutorial.json"
        if path.is_symlink() or save.is_symlink():
            raise ValueError("A legacy profile or save is a symlink. Supply regular backup files.")
        if path.is_file() and save.is_file():
            pairs.append(key)
    if len(pairs) != 1:
        raise ValueError("Expected one complete legacy save and its matching profile. "
                         "For multiple villages use --village with the selected 64-hex profile filename stem.")
    key, = pairs
    try:
        summary, profile, saved, profile_hash, save_hash = _candidate(source, key, "")
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise ValueError("The selected legacy profile and save are invalid or incompatible.") from exc
    if saved.get("normal") is None:
        tutorial_checkpoint(saved)
    repository = SqliteSaveRepository(destination)
    LegacySaveImporter(repository)._import_record(key, profile, saved, profile_hash, save_hash,
                                                  True, True, launch_copy=summary)


def import_save(source, state, selection):
    source = source.expanduser().resolve(strict=True)
    with new_directory(state):
        if source.is_dir():
            copy_legacy(source, state / DB_NAME, selection)
            write_state(state, "legacy")
        else:
            chosen = copy_backup(source, state / DB_NAME, selection)
            write_state(state, "backup", chosen)
