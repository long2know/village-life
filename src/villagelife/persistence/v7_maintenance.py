"""Lossless gameplay-state maintenance for the single local Android server.

Only obsolete transport reply bodies are discarded. Keys, digests, revision,
all non-RPC receipts and all gameplay history remain unchanged.
Run startup maintenance before accepting clients; never VACUUM on a click.
"""
import logging
import re
import shutil
import time

LOG = logging.getLogger(__name__)
_SESSION = re.compile(r"original:([0-9a-f]{32}):(?:[0-9]{1,3}|slot:-?[0-9]+)")


def stale_keys(db):
    current = {(r[0], r[1]) for r in db.execute(
        "SELECT village_id,session_token FROM original_client_devices")}
    for row in db.execute("SELECT village_id,operation_key FROM receipts "
                          "WHERE operation_key GLOB 'original:*' AND response_json!='{}'"):
        match = _SESSION.fullmatch(row[1])
        if match and (row[0], match[1]) not in current:
            yield row[0], row[1]


def compact_startup(repo):
    """Call before server starts; no authenticated requests can be in flight."""
    with repo.connect() as db:
        # First-run DB may not have session schema until game is constructed.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='original_client_devices'").fetchone():
            return 0
        keys = list(stale_keys(db))
    if keys:
        marker = repo.path.parent / "backups" / "worlds-before-v7-receipts.sqlite3"
        if not marker.exists():
            repo.backup_to(marker)
        with repo.transaction() as db:
            # Recheck in transaction even though startup is single-threaded.
            keys = list(stale_keys(db))
            db.executemany("UPDATE receipts SET response_json='{}' WHERE village_id=? AND operation_key=?", keys)
    # Free SQLite pages can be reused automatically. Compact the actual file
    # only when fragmentation is substantial and enough disk space is present.
    with repo.connect() as db:
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        free = db.execute("PRAGMA freelist_count").fetchone()[0]
        if free * page_size >= 4 * 1024 * 1024 and free * 4 >= pages:
            if shutil.disk_usage(repo.path.parent).free > pages * page_size * 3:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                db.execute("VACUUM")
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    LOG.info("V7 maintenance: retired %d RPC responses", len(keys))
    return len(keys)


def trim_rolling_replies(repo, identity, high):
    """Drop bodies well outside the 499-slot replay window, not dedup keys.

    Caller serializes local login/process; run at most once per 1024 issued
    slots. Keep an additional margin for delayed responses.
    """
    prefix = "original:" + identity.session_token + ":slot:"
    cutoff = high - 1500
    if cutoff <= 0:
        return
    with repo.transaction() as db:
        db.execute("UPDATE receipts SET response_json='{}' WHERE village_id=? "
                   "AND operation_key>=? AND operation_key<? "
                   "AND CAST(substr(operation_key,?) AS INTEGER)<? AND response_json!='{}'",
                   (identity.village_id, prefix, prefix[:-1] + ";", len(prefix)+1, cutoff))
