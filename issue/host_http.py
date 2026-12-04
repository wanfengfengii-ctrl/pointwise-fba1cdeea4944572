import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import ThreadingHTTPServer
from pathlib import Path

from display.close import decode_close_result
from editor.answers import AnswerDraft, init_answers
from editor.confirmation import confirm
from editor.groups import init_groups
from intake.cutoff import cut_off_round
from intake.questions import init_questions, list_accepted_questions, submit
from intake.rounds import init_rounds, open_round
from issue.history import init_issue_history, parse_reference, publish
from issue.host_store import host_write, open_host_store
from issue.playlists import init_playlists
from review.archive import init_folios
from review.lookup import read
from review.reconciliation import reconcile
from service import JsonHandler, Rejected, array, fields, run_server, text, texts


def initialize_host(path):
    with closing(open_host_store(path, initialize=True)) as db, host_write(db):
        init_rounds(db)
        init_questions(db)
        init_answers(db)
        init_groups(db)
        init_playlists(db)
        init_issue_history(db)
        init_folios(db)


class HostRequestHandler(JsonHandler):
    def do_POST(self):
        self.respond(self.route)

    def route(self, path, body):
        if path not in ('/open', '/questions', '/cutoff', '/submit', '/confirm', '/publish', '/reconcile', '/read'):
            raise Rejected('unknown_endpoint', 404)
        if not isinstance(body, dict):
            raise Rejected('invalid_input', 400)
        round_id = text(body.get('round_id'))
        with closing(open_host_store(self.server.store_path)) as db:
            if path == '/open':
                fields(body, 'round_id')
                return asdict(open_round(db, round_id))
            if path == '/questions':
                fields(body, 'round_id')
                return {'questions': [asdict(question) for question in list_accepted_questions(db, round_id)]}
            if path == '/cutoff':
                fields(body, 'round_id')
                return asdict(cut_off_round(db, round_id))
            if path == '/submit':
                fields(body, 'round_id', 'question_id', 'text')
                return asdict(submit(db, round_id, body['question_id'], body['text']))
            if path == '/confirm':
                fields(body, 'round_id', 'answer_id', 'question_ids', 'text')
                draft = AnswerDraft(body['answer_id'], texts(body['question_ids']), body['text'])
                return confirm(db, round_id, draft)
            if path == '/publish':
                if body.keys() != {'round_id', 'signing_id'} and body.keys() != {
                        'round_id', 'signing_id', 'reference_answer_id', 'reference_text'}:
                    raise Rejected('invalid_input', 400)
                return publish(db, round_id, body['signing_id'], parse_reference(body))
            if path == '/reconcile':
                fields(body, 'round_id', 'folio_id', 'closes')
                closes = tuple(decode_close_result(value) for value in array(body['closes']))
                return reconcile(db, round_id, text(body['folio_id']), closes).to_payload()
            fields(body, 'round_id', 'folio_id')
            return {'folio': read(db, round_id, text(body['folio_id']))}


def serve_host(path, port=0):
    initialize_host(path)
    server = ThreadingHTTPServer(('127.0.0.1', port), HostRequestHandler)
    server.store_path = Path(path)
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the lecture host service on loopback.')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=0)
    args = parser.parse_args()
    try:
        server = serve_host(args.db, args.port)
    except Rejected as exc:
        parser.error(exc.code)
    run_server(server)


if __name__ == '__main__':
    main()
