import json
import signal
import sqlite3
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler


class Rejected(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code = code
        self.status = status


def fields(value, *names):
    if not isinstance(value, dict) or value.keys() != set(names):
        raise Rejected('invalid_input', 400)
    return value


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise Rejected('invalid_input', 400)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise Rejected('invalid_input', 400) from exc
    return value


def integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise Rejected('invalid_input', 400)
    return value


def array(value):
    if not isinstance(value, list):
        raise Rejected('invalid_input', 400)
    return value


def texts(value):
    return tuple(text(item) for item in array(value))


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


@contextmanager
def write(db):
    db.execute('BEGIN IMMEDIATE')
    with db:
        yield db


def open_store(path, role, *, initialize=False):
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        if initialize:
            with write(db):
                db.execute('''CREATE TABLE IF NOT EXISTS service_identity (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    role TEXT NOT NULL
                )''')
                db.execute('INSERT OR IGNORE INTO service_identity VALUES (1, ?)', (role,))
                _check_store(db, role)
        else:
            _check_store(db, role)
        return db
    except BaseException:
        db.close()
        raise


def _check_store(db, role):
    actual = db.execute('SELECT role FROM service_identity WHERE singleton = 1').fetchone()
    if actual is None or actual['role'] != role:
        raise Rejected('wrong_store', 400)


class JsonHandler(BaseHTTPRequestHandler):
    def respond(self, dispatch):
        try:
            try:
                length = int(self.headers.get('Content-Length', ''))
                if length < 1:
                    raise ValueError('empty request body')
                body = json.loads(self.rfile.read(length).decode('utf-8'))
            except (ValueError, OverflowError, RecursionError) as exc:
                raise Rejected('invalid_input', 400) from exc
            result = dispatch(self.path, body)
            status = 200
        except Rejected as exc:
            status = exc.status
            result = {'error': exc.code}
        encoded = pack(result).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(encoded)))
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, format, *args):
        return


def _terminate(signum, frame):
    raise KeyboardInterrupt()


def run_server(server):
    # SIGTERM should unwind the same way as Ctrl-C so callers' cleanup
    # (for example the lane endpoint file) always runs.
    signal.signal(signal.SIGTERM, _terminate)
    with server:
        print(pack({'port': server.server_port}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def request_json(port, path, body):
    encoded = pack(body).encode('utf-8')
    with closing(HTTPConnection('127.0.0.1', port, timeout=8)) as conn:
        conn.request('POST', path, body=encoded, headers={'Content-Type': 'application/json'})
        with conn.getresponse() as response:
            return response.status, json.loads(response.read())
