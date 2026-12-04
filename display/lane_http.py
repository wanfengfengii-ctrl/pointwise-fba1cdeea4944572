import argparse
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path

from display.citation import cite, peer_basis
from display.close import close, encode_close_result
from display.emission import emit
from display.loading import install
from display.peering import register_endpoint, remove_endpoint
from display.receipts import encode_receipt, receipt
from display.store import init_lane_store, open_lane_store
from issue.dispatch import LANES, require_lane
from issue.installation import decode_lane_manifest
from service import JsonHandler, Rejected, fields, run_server, text


class LaneRequestHandler(JsonHandler):
    def do_POST(self):
        self.respond(self.route)

    def route(self, path, body):
        if path == '/install':
            argument = 'manifest'
        elif path == '/close':
            argument = 'close_id'
        elif path in ('/emit', '/receipt'):
            argument = 'dispatch_id'
        elif path == '/cite':
            argument = 'request_id'
        elif path == '/peer/basis':
            argument = 'requester_lane'
        elif path == '/peer/ping':
            argument = None
        else:
            raise Rejected('unknown_endpoint', 404)
        if not isinstance(body, dict):
            raise Rejected('invalid_input', 400)
        if path == '/peer/ping':
            fields(body)
            return {'ok': True}
        with closing(open_lane_store(self.server.store_path, self.server.lane)) as db:
            if path == '/peer/basis':
                fields(body, 'round_id', 'lane', 'dispatch_id', 'requester_lane')
                round_id = text(body['round_id'])
                lane = require_lane(text(body['lane']))
                if round_id != self.server.round_id or lane != self.server.lane:
                    raise Rejected('wrong_round', 400)
                return peer_basis(db, round_id, lane, text(body['dispatch_id']),
                                  require_lane(text(body['requester_lane'])))
            expected = ['round_id', 'lane', argument]
            if path == '/cite':
                expected.append('dispatch_id')
            fields(body, *expected)
            round_id = text(body['round_id'])
            lane = require_lane(text(body['lane']))
            if round_id != self.server.round_id:
                raise Rejected('wrong_round', 400)
            if lane != self.server.lane:
                raise Rejected('wrong_lane', 400)
            if path == '/install':
                manifest = decode_lane_manifest(body['manifest'])
                return install(db, round_id, lane, manifest)
            if path == '/close':
                return encode_close_result(close(db, round_id, lane, text(body['close_id'])))
            dispatch_id = text(body['dispatch_id'])
            if path == '/emit':
                return encode_receipt(emit(db, round_id, lane, dispatch_id))
            if path == '/cite':
                return encode_receipt(cite(db, self.server.store_path, round_id, lane,
                                           dispatch_id, text(body['request_id'])))
            first = receipt(db, round_id, lane, dispatch_id)
            return {'receipt': encode_receipt(first) if first is not None else None}


class LaneServer(ThreadingHTTPServer):
    def __init__(self, address, handler, store_path, lane, round_id):
        super().__init__(address, handler)
        self.store_path = Path(store_path)
        self.lane = lane
        self.round_id = round_id
        self.endpoint_target = None


def serve_lane(path, lane, round_id, port=0):
    require_lane(lane)
    text(round_id)
    with closing(open_lane_store(path, lane, initialize=True)) as db:
        init_lane_store(db)
    server = LaneServer(('127.0.0.1', port), LaneRequestHandler, path, lane, round_id)
    return server


def main():
    parser = argparse.ArgumentParser(description='Run one lecture caption lane on loopback.')
    parser.add_argument('--db', required=True)
    parser.add_argument('--lane', required=True, choices=LANES)
    parser.add_argument('--round', required=True, dest='round_id')
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    try:
        server = serve_lane(args.db, args.lane, args.round_id, args.port)
    except Rejected as exc:
        parser.error(exc.code)
    target = register_endpoint(Path(args.db), args.round_id, args.lane, server.server_port)
    server.endpoint_target = target
    try:
        run_server(server)
    finally:
        remove_endpoint(target)


if __name__ == '__main__':
    main()
