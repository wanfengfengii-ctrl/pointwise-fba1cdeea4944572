from intake.rounds import get_round
from issue.host_store import host_write
from service import Rejected


def cut_off_round(db, round_id):
    with host_write(db):
        get_round(db, round_id)
        db.execute('UPDATE rounds SET accepting = 0 WHERE round_id = ?', (round_id,))
        return get_round(db, round_id)


def require_cutoff(db, round_id):
    current = get_round(db, round_id)
    if current.accepting:
        raise Rejected('round_open')
    return current
