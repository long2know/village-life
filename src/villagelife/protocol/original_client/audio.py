"""Read-only audio diagnostics for the original-client build.

The client owns every music and effect asset in its local OBB and mixes them
itself. This backend stores the player's two audio toggles and nothing else, so
these helpers only *report* state. They must never rewrite settings, the OBB,
the emulator configuration or the database.

Evidence behind the CPU advice: the client streams area music through a long
buffered decode loop (roughly a ten second AudioTrack). When the guest has too
few cores that loop underruns, which is audible as distorted music while short
one-shot effects remain clean. `dumpsys media.audio_flinger` shows the underrun
counter on the 44.1 kHz music track only.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from villagelife.platforms import bluestacks as bs

_SAVED_NOTE = ('Saved by the game Settings dialog. This server stores the value '
               'verbatim and never changes it.')
_CLIENT_LOCAL_NOTE = ('Music and effects are played from the local OBB. The server '
                      'does not mix, stream or transcode audio.')


def _setting(value) -> str | None:
    """Normalise a stored toggle. Values are persisted as client-style strings.

    SQLite's JSON functions return integers for JSON booleans, so ``0``/``1``
    are mapped back to ``false``/``true`` for older or hand-edited saves.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        if value in (0, 1):
            return 'true' if value else 'false'
        return str(value)
    text = str(value).strip().lower()
    return text or None


def saved_audio(db: Path, village_id: str | None = None) -> dict:
    """Report the player's audio toggles without modifying the database."""
    path = Path(db)
    if not path.is_file():
        return {'villageId': None, 'areaId': None, 'music': None, 'sound': None,
                'note': 'No village database exists yet.'}

    query = ("SELECT village_id, area_id, music, sound FROM ("
             " SELECT v.village_id AS village_id,"
             "        json_extract(v.payload_json, '$.originalSave.normal.areaId') AS area_id,"
             "        json_extract(v.payload_json, '$.originalSave.gameSettings.musicEnabled') AS music,"
             "        json_extract(v.payload_json, '$.originalSave.gameSettings.soundEnabled') AS sound,"
             "        v.updated_at AS updated_at"
             " FROM villages v"
             " WHERE json_type(v.payload_json, '$.originalSave') = 'object'")
    params: tuple = ()
    if village_id:
        query += ' AND v.village_id = ?'
        params = (village_id,)
    query += ' ORDER BY updated_at DESC LIMIT 1)'

    try:
        with closing(sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True)) as conn:
            row = conn.execute(query, params).fetchone()
    except sqlite3.Error:
        return {'villageId': village_id, 'areaId': None, 'music': None, 'sound': None,
                'note': 'The village database could not be read.'}

    if row is None:
        return {'villageId': village_id, 'areaId': None, 'music': None, 'sound': None,
                'note': 'No original-client village was found.'}
    return {'villageId': row[0], 'areaId': row[1],
            'music': _setting(row[2]), 'sound': _setting(row[3]),
            'note': _SAVED_NOTE}


def instance_cpu(binding: Path) -> dict:
    """Report the bound instance's CPU allocation, which drives the advice."""
    ident = None
    try:
        ident = json.loads(Path(binding).read_text(encoding='utf-8-sig')).get('id')
    except (OSError, ValueError):
        pass
    if not ident:
        return {'instance': None, 'name': None, 'cores': None, 'ok': None,
                'advice': 'No BlueStacks instance is bound yet.'}

    try:
        rows = {row.id: row for row in bs.list_instances()}
    except bs.InstanceError as exc:
        return {'instance': ident, 'name': None, 'cores': None, 'ok': None,
                'advice': str(exc)}
    row = rows.get(ident)
    if row is None:
        return {'instance': ident, 'name': None, 'cores': None, 'ok': None,
                'advice': 'The bound instance is no longer listed by BlueStacks.'}

    advice = bs.audio_cpu_advice(row.cpus)
    return {'instance': row.id, 'name': row.display_name, 'cores': row.cpus,
            'ok': advice is None, 'advice': advice,
            'recommended': bs.MIN_AUDIO_CPUS}


def area_music(definitions, area_id: int | None) -> dict:
    """Resolve the authored background music for an area, for support reports."""
    if area_id is None:
        return {'areaId': None, 'error': 'The village has no current area.'}
    try:
        area, scenario = definitions.scenario_for_area(int(area_id))
    except (KeyError, ValueError, TypeError) as exc:
        return {'areaId': area_id, 'error': f'Unknown area definition: {exc}'}

    music_id = scenario.get('backgroundMusic')
    result = {'areaId': int(area_id), 'area': area.get('name'),
              'scenario': scenario.get('name'), 'musicId': music_id}
    try:
        row = definitions.item('audio', music_id)
    except KeyError:
        result['error'] = 'The music identifier has no audio row.'
        return result
    result['musicName'] = row.get('name')
    result['asset'] = row.get('asset') or None
    if str(music_id) == '0' or not result['asset']:
        result['note'] = 'This area is authored without background music.'
    return result


def report(db: Path, *, village_id: str | None = None,
           game_tables: Path | None = None,
           binding: Path | None = None) -> dict:
    """Assemble the read-only audio report used by the CLI and launcher.

    ``binding`` defaults to the binding beside the save, but callers that may
    open an imported village should pass the canonical state binding so the
    instance advice still resolves.
    """
    saved = saved_audio(db, village_id)
    binding_path = (Path(binding) if binding is not None
                    else Path(db).parent / 'bluestacks-binding.json')
    result = {
        'saved': saved,
        'instance': instance_cpu(binding_path),
        'notes': [_CLIENT_LOCAL_NOTE, _SAVED_NOTE],
    }
    if game_tables:
        from villagelife.protocol.original_client.catalog import OriginalDefinitions
        try:
            definitions = OriginalDefinitions(Path(game_tables))
        except (OSError, ValueError) as exc:
            result['music'] = {'error': f'Game tables unavailable: {exc}'}
        else:
            result['music'] = area_music(definitions, saved.get('areaId'))
    return result
