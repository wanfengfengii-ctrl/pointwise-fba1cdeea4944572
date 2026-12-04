from contextlib import contextmanager

from service import open_store, write


def open_host_store(path, *, initialize=False):
    return open_store(path, 'host', initialize=initialize)


@contextmanager
def host_write(db):
    with write(db):
        yield db
