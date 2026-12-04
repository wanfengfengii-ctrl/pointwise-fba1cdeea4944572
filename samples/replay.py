import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from display.lane_http import serve_lane
from issue.host_http import serve_host
from service import pack, request_json


def load_sample():
    return json.loads(Path(__file__).with_name('old_round.json').read_text(encoding='utf-8'))


@contextmanager
def running(server):
    with server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        worker.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            worker.join()


def _call(port, path, **body):
    status, response = request_json(port, path, body)
    if status != 200:
        raise RuntimeError(f'{path} returned {status}: {response}')
    return response


def _check_equal(expected, actual):
    if expected != actual:
        raise AssertionError(f'expected {expected!r}, got {actual!r}')


def replay(directory):
    sample = load_sample()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    host_db = directory / 'host.sqlite3'
    scope = {'round_id': sample['round_id']}
    folio_key = {**scope, 'folio_id': sample['folio_id']}
    closes = {}
    with running(serve_host(host_db)) as host:
        _call(host, '/open', **scope)
        for sequence, question in enumerate(sample['questions'], start=1):
            accepted = _call(host, '/submit', **scope, **question)
            _check_equal({**scope, **question, 'sequence': sequence}, accepted)
        for answer in sample['answers']:
            _call(host, '/confirm', **scope, **answer)
        _call(host, '/cutoff', **scope)
        publication = _call(host, '/publish', **scope, signing_id=sample['signing_id'])
        for lane in ('hall', 'waiting'):
            lane_scope = {**scope, 'lane': lane}
            with running(serve_lane(directory / f'{lane}.sqlite3', lane, sample['round_id'])) as port:
                manifest = publication['manifests'][lane]
                _call(port, '/install', **lane_scope, manifest=manifest)
                for item in manifest['dispatches'][:sample['shown'][lane]]:
                    key = {**lane_scope, 'dispatch_id': item['dispatch_id']}
                    first = _call(port, '/emit', **key)
                    _check_equal(first, _call(port, '/receipt', **key)['receipt'])
                closes[lane] = _call(port, '/close', **lane_scope, close_id=f'close-{lane}')
        intermediate = _call(host, '/reconcile', **folio_key, closes=[closes['hall']])
        if intermediate['status'] == 'pending':
            _check_equal(['waiting'], intermediate['missing_lanes'])
        else:
            _check_equal('sealed', intermediate['status'])
        outcome = _call(host, '/reconcile', **folio_key, closes=[closes['waiting']])
        _check_equal('sealed', outcome['status'])
        folio = outcome['folio']
    with running(serve_host(host_db)) as host:
        opened = _call(host, '/read', **folio_key)['folio']
    _check_equal(folio, opened)
    _check_equal(sample['expected'], folio['coverage'])
    _check_equal(closes, folio['closes'])
    projected = {
        lane: [[first['sequence'], first['answer_id'], first['text'], first['question_ids']]
               for first in result['receipts']]
        for lane, result in opened['closes'].items()
    }
    _check_equal(sample['expected_receipts'], projected)
    return folio, projected


def main():
    parser = argparse.ArgumentParser(description='Replay a completed lecture from its paper questions.')
    parser.add_argument('--directory', type=Path)
    args = parser.parse_args()
    if args.directory is None:
        with TemporaryDirectory() as directory:
            folio, projected = replay(directory)
    else:
        folio, projected = replay(args.directory)
    sample = load_sample()
    evidence = {
        'case_id': 'v8.asymmetric_coverage',
        'input': {key: sample[key] for key in ('round_id', 'questions', 'answers', 'shown')},
        'expected': sample['expected'],
        'actual': folio['coverage'],
        'downstream_expected': sample['expected_receipts'],
        'downstream_actual': projected,
        'code_paths': ['display/emission.py', 'display/close.py', 'review/close_evidence.py',
                       'review/coverage.py', 'review/reconciliation.py', 'review/lookup.py'],
        'oracle': '从 P/Q/R/U 名册手算。大厅接 A 覆盖 P/R，候场接 A、B 覆盖 P/Q/R。重开读回的实际序、文字和成员逐项与样例期望比较。',
    }
    print('POINTWISE_SCENARIO ' + pack(evidence))


if __name__ == '__main__':
    main()
