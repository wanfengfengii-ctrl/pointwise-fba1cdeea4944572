import json
import os
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from http.client import HTTPConnection

from issue.dispatch import LANES
from service import Rejected, pack


@dataclass(frozen=True)
class PeerEndpoint:
    port: int
    round_id: str
    lane: str


def endpoint_file(db_path, round_id, lane):
    return Path(db_path).resolve().parent / f'lane-endpoint.{round_id}.{lane}.json'


def register_endpoint(db_path, round_id, lane, port):
    target = endpoint_file(db_path, round_id, lane)
    payload = pack({'port': port, 'round_id': round_id, 'lane': lane})
    temporary = target.with_suffix('.json.tmp')
    temporary.write_text(payload, encoding='utf-8')
    os.replace(temporary, target)
    return target


def remove_endpoint(target):
    try:
        Path(target).unlink()
    except FileNotFoundError:
        pass


def find_peer(db_path, round_id, lane):
    other = 'waiting' if lane == 'hall' else 'hall'
    target = endpoint_file(db_path, round_id, other)
    try:
        payload = json.loads(target.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError, OSError):
        return None
    if not isinstance(payload, dict) or payload.get('round_id') != round_id or payload.get('lane') != other:
        return None
    port = payload.get('port')
    if type(port) is not int or port <= 0:
        return None
    # Probe the peer so a stale endpoint file left by a hard-killed process is
    # treated as "peer unavailable" rather than a false connection.
    try:
        with closing(HTTPConnection('127.0.0.1', port, timeout=1.0)) as conn:
            conn.request('POST', '/peer/ping', body=b'{}',
                         headers={'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                response.read()
                if response.status != 200:
                    return None
    except OSError:
        return None
    return PeerEndpoint(port, round_id, other)


def peer_post(port, path, body, timeout=2.0):
    encoded = pack(body).encode('utf-8')
    try:
        with closing(HTTPConnection('127.0.0.1', port, timeout=timeout)) as conn:
            conn.request('POST', path, body=encoded,
                         headers={'Content-Type': 'application/json'})
            with conn.getresponse() as response:
                return response.status, json.loads(response.read())
    except (OSError, ValueError) as exc:
        raise Rejected('peer_unavailable', 202) from exc


def other_lane(lane):
    if lane not in LANES:
        raise Rejected('wrong_lane', 400)
    return 'waiting' if lane == 'hall' else 'hall'
