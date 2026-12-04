import json
from dataclasses import asdict, dataclass

from display.close import CloseResult, decode_close_result, encode_close_result
from review.close_evidence import VerifiedClose
from review.coverage import CoverageDirectory, LaneCoverage
from service import pack


@dataclass(frozen=True)
class Folio:
    round_id: str
    folio_id: str
    version: int
    closes: dict[str, CloseResult]
    coverage: CoverageDirectory


def encode_folio(folio):
    return {
        'round_id': folio.round_id,
        'folio_id': folio.folio_id,
        'version': folio.version,
        'closes': {lane: encode_close_result(result) for lane, result in folio.closes.items()},
        'coverage': asdict(folio.coverage),
    }


def _decode_folio(payload):
    coverage = payload['coverage']
    return Folio(
        round_id=payload['round_id'],
        folio_id=payload['folio_id'],
        version=payload['version'],
        closes={lane: decode_close_result(result) for lane, result in payload['closes'].items()},
        coverage=CoverageDirectory(
            lanes={lane: LaneCoverage(tuple(result['answered']), tuple(result['unanswered']))
                   for lane, result in coverage['lanes'].items()},
            round_unanswered=tuple(coverage['round_unanswered']),
        ),
    )


def init_folios(db):
    db.execute('''CREATE TABLE IF NOT EXISTS verified_closes (
        round_id TEXT NOT NULL REFERENCES playlists(round_id),
        folio_id TEXT NOT NULL,
        lane TEXT NOT NULL,
        close_json TEXT NOT NULL,
        PRIMARY KEY (round_id, folio_id, lane)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS folios (
        round_id TEXT NOT NULL REFERENCES playlists(round_id),
        folio_id TEXT NOT NULL,
        folio_json TEXT NOT NULL,
        PRIMARY KEY (round_id, folio_id)
    )''')


def get_verified_closes(db, round_id, folio_id):
    rows = db.execute('''SELECT lane, close_json FROM verified_closes
        WHERE round_id = ? AND folio_id = ?''', (round_id, folio_id))
    return {row['lane']: VerifiedClose(decode_close_result(json.loads(row['close_json']))) for row in rows}


def save_verified_close(db, folio_id, verified):
    result = verified.result
    db.execute('INSERT INTO verified_closes VALUES (?, ?, ?, ?)',
               (result.round_id, folio_id, result.lane, pack(encode_close_result(result))))


def seal_folio(db, folio):
    db.execute('INSERT INTO folios VALUES (?, ?, ?)',
               (folio.round_id, folio.folio_id, pack(encode_folio(folio))))


def get_sealed_folio(db, round_id, folio_id):
    row = db.execute('SELECT folio_json FROM folios WHERE round_id = ? AND folio_id = ?',
                     (round_id, folio_id)).fetchone()
    return _decode_folio(json.loads(row['folio_json'])) if row is not None else None
