import json
import subprocess
import sys
import unittest
from copy import deepcopy
from http.client import RemoteDisconnected
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread

from service import request_json


class ReplyLost(Exception):
    pass


class ServiceProcess:
    def __init__(self, module, directory, name, *options):
        self.command = [sys.executable, '-B', '-m', module, '--db', str(directory / f'{name}.sqlite3'), *options]
        self.process = None
        self.port = None

    def start(self):
        if self.process is not None:
            raise RuntimeError('service already started')
        self.process = subprocess.Popen(self.command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        ready = Queue()
        output = self.process.stdout

        def first_line():
            ready.put(output.readline())

        worker = Thread(target=first_line, daemon=True)
        worker.start()
        try:
            line = ready.get(timeout=8)
            try:
                self.port = json.loads(line)['port']
            except (ValueError, KeyError, TypeError) as exc:
                raise RuntimeError(f'service failed to announce a port: {line.strip()}') from exc
        except BaseException:
            self.stop()
            raise
        return self

    def stop(self):
        if self.process is None:
            return
        process = self.process
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        self.process = None
        self.port = None

    def restart(self):
        self.stop()
        return self.start()

    def post(self, path, body):
        if self.port is None:
            raise RuntimeError('service is stopped')
        return request_json(self.port, path, body)

    def call(self, path, **body):
        status, response = self.post(path, body)
        if status != 200:
            raise AssertionError(f'{path} returned {status}: {response}')
        return response


class HeldPost:
    def __init__(self, target, path, body):
        self.target = target
        self.path = path
        self.body = deepcopy(body)
        self.released = False

    def release(self):
        if self.released:
            raise RuntimeError('request already released')
        self.released = True
        return self.target.call(self.path, **self.body)


def drop_reply(target, path, body):
    outcome = Queue()

    class Relay(BaseHTTPRequestHandler):
        def do_POST(self):
            self.close_connection = True
            try:
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                status, _ = target.post(self.path, request)
                outcome.put(status)
            except Exception as exc:
                outcome.put(exc)

    with HTTPServer(('127.0.0.1', 0), Relay) as relay:
        relay.timeout = 8
        worker = Thread(target=relay.handle_request, daemon=True)
        worker.start()
        try:
            request_json(relay.server_port, path, body)
        except RemoteDisconnected:
            status = outcome.get(timeout=8)
        else:
            raise AssertionError('the relay returned a reply')
        finally:
            worker.join(timeout=9)
    if isinstance(status, Exception):
        raise status
    if status != 200:
        raise AssertionError(f'expected a committed operation at {path}, got HTTP {status}')
    raise ReplyLost(path)


class LectureCase(unittest.TestCase):
    round_id = 'S'
    answers = {'A': '九点开放', 'B': '出口领取讲义'}

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.host = self.start_service('issue.host_http', 'host')
        self.lanes = {}
        self.host_call('/open')

    def start_service(self, module, name, *options):
        endpoint = ServiceProcess(module, self.directory, name, *options)
        self.addCleanup(endpoint.stop)
        return endpoint.start()

    def start_lane(self, lane):
        if lane not in self.lanes:
            self.lanes[lane] = self.start_service('display.lane_http', lane,
                                                  '--lane', lane, '--round', self.round_id)
        return self.lanes[lane]

    def host_call(self, path, **body):
        return self.host.call(path, **{'round_id': self.round_id, **body})

    def submit(self, question_id, body=None, **scope):
        return self.host_call('/submit', question_id=question_id,
                              text=question_id if body is None else body, **scope)

    def confirm(self, answer_id, question_ids, body=None):
        return self.host_call('/confirm', answer_id=answer_id, question_ids=question_ids,
                              text=self.answers[answer_id] if body is None else body)

    def prepare(self, *, include_unconfirmed=False):
        for question_id in ('P', 'Q', 'R'):
            self.submit(question_id)
        if include_unconfirmed:
            self.submit('U')
        self.confirm('B', ['Q'])
        self.confirm('A', ['R', 'P'])
        self.host_call('/cutoff')
        return self.host_call('/publish', signing_id='sign')['manifests']

    def lane_body(self, lane, **body):
        return {'round_id': self.round_id, 'lane': lane, **body}

    def install(self, lane, manifest):
        return self.start_lane(lane).call('/install', **self.lane_body(lane, manifest=manifest))

    def emit_body(self, lane, dispatch):
        return self.lane_body(lane, dispatch_id=dispatch['dispatch_id'])

    def emit(self, lane, dispatch):
        return self.lanes[lane].call('/emit', **self.emit_body(lane, dispatch))

    def lookup(self, lane, dispatch):
        return self.lanes[lane].call('/receipt', **self.emit_body(lane, dispatch))['receipt']

    def close_lane(self, lane, close_id=None):
        return self.lanes[lane].call('/close', **self.lane_body(lane, close_id=close_id or f'{lane}-close'))

    def reconcile(self, *closes, folio_id='folio'):
        return self.host_call('/reconcile', folio_id=folio_id, closes=list(closes))

    def assert_rejected(self, service, path, body, status, code):
        self.assertEqual(service.post(path, body), (status, {'error': code}))

    def assert_host_rejected(self, path, status, code, **body):
        self.assert_rejected(self.host, path, {'round_id': self.round_id, **body}, status, code)
