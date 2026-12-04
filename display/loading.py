import json
from dataclasses import dataclass

from display.store import lane_write
from issue.installation import LaneManifest, decode_lane_manifest, encode_lane_manifest
from service import Rejected, pack


@dataclass(frozen=True)
class Installation:
    manifest: LaneManifest
    completed_position: int

    def acknowledgment(self):
        manifest = self.manifest
        return {
            'round_id': manifest.round_id,
            'lane': manifest.lane,
            'version': manifest.version,
            'installation_id': pack([manifest.round_id, manifest.version, manifest.lane]),
            'start_position': 1,
        }


def install(db, round_id, lane, manifest):
    if manifest.round_id != round_id:
        raise Rejected('wrong_round', 400)
    if manifest.lane != lane:
        raise Rejected('wrong_lane', 400)
    with lane_write(db):
        original = get_installation(db, round_id)
        if original is not None:
            if original.manifest != manifest:
                raise Rejected('installation_conflict')
            return original.acknowledgment()
        encoded = pack(encode_lane_manifest(manifest))
        db.execute('INSERT INTO installations VALUES (?, ?, 0)', (round_id, encoded))
        return Installation(manifest, 0).acknowledgment()


def get_installation(db, round_id):
    row = db.execute('''SELECT manifest_json, completed_position FROM installations
        WHERE round_id = ?''', (round_id,)).fetchone()
    if row is None:
        return None
    manifest = decode_lane_manifest(json.loads(row['manifest_json']))
    return Installation(manifest, row['completed_position'])


def get_next_dispatch(installation):
    dispatches = installation.manifest.dispatches
    if installation.completed_position == len(dispatches):
        return None
    return dispatches[installation.completed_position]


def advance_position(db, installation):
    db.execute('UPDATE installations SET completed_position = ? WHERE round_id = ?',
               (installation.completed_position + 1, installation.manifest.round_id))
