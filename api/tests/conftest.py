import time

import pytest

from folio.storage import LOCAL_SESSION_COOKIE, local_db, token_digest


@pytest.fixture
def session_headers():
    def issue(letter):
        token = letter * 64
        owner = f"test-{letter}"
        with local_db() as db:
            db.execute("insert or ignore into local_accounts values (?,?,?)",
                       (owner, f"{owner}@example.net", f"{'0' * 32}:{'0' * 128}"))
            db.execute("insert or replace into local_sessions values (?,?,?)",
                       (token_digest(token), owner, int(time.time()) + 600))
        return {"Cookie": f"{LOCAL_SESSION_COOKIE}={token}"}

    return issue
