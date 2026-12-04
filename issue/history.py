from dataclasses import replace

from intake.cutoff import require_cutoff
from issue.dispatch import LANES
from issue.host_store import host_write
from issue.installation import build_lane_manifest, encode_lane_manifest
from issue.playlists import (ReferenceConfig, find_round_playlist, make_playlist_snapshot,
                             save_playlist)
from service import Rejected, text


def init_issue_history(db):
    db.execute('''CREATE TABLE IF NOT EXISTS signings (
        signing_id TEXT PRIMARY KEY,
        round_id TEXT NOT NULL REFERENCES playlists(round_id)
    )''')


def find_signing(db, signing_id):
    row = db.execute('SELECT round_id FROM signings WHERE signing_id = ?', (signing_id,)).fetchone()
    return row['round_id'] if row is not None else None


def parse_reference(body):
    present = ('reference_answer_id' in body, 'reference_text' in body)
    if not any(present):
        return None
    if not all(present):
        raise Rejected('invalid_input', 400)
    return ReferenceConfig(text(body['reference_answer_id']), text(body['reference_text']))


def publish(db, round_id, signing_id, requested=None):
    text(signing_id)
    with host_write(db):
        signing_round = find_signing(db, signing_id)
        if signing_round is not None and signing_round != round_id:
            raise Rejected('signing_conflict')
        require_cutoff(db, round_id)
        snapshot = find_round_playlist(db, round_id)
        if snapshot is None:
            snapshot = make_playlist_snapshot(db, round_id)
            if requested is not None:
                if not any(item.answer_id == requested.answer_id for item in snapshot.items):
                    raise Rejected('reference_answer_not_found')
                snapshot = replace(snapshot, reference=requested)
            save_playlist(db, snapshot)
        elif requested is not None and requested != snapshot.reference:
            raise Rejected('reference_conflict')
        if signing_round is None:
            db.execute('INSERT INTO signings VALUES (?, ?)', (signing_id, round_id))
        return {
            'round_id': round_id,
            'version': snapshot.version,
            'manifests': {
                lane: encode_lane_manifest(build_lane_manifest(snapshot, lane)) for lane in LANES
            },
        }
