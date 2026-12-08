"""Offline checks for the shared approval guard and independent deadline worker."""
from contextlib import contextmanager

import pytest

from app.resolution.service import approval_is_current
from app.routing.priority import compute_priority
from app.resolution import worker


@pytest.mark.parametrize('approval,members,votes,expected', [
    (None, [{'status':'awaiting_verification'}], [], False),
    ({'status':'pending'}, [], [], False),
    ({'status':'cancelled'}, [{'status':'awaiting_verification'}], [], False),
    ({'status':'rejected'}, [{'status':'awaiting_verification'}], [], False),
    ({'status':'confirmed'}, [{'status':'awaiting_verification'}], [], False),
    ({'status':'pending'}, [{'status':'awaiting_verification'},{'status':'reopened'}], [], False),
    ({'status':'pending'}, [{'status':'awaiting_verification'}], [{'resolved':False}], False),
    ({'status':'pending'}, [{'status':'awaiting_verification'}], [], True),
    ({'status':'pending'}, [{'status':'awaiting_verification'}]*3, [{'resolved':True}], True),
])
def test_approval_guard(approval, members, votes, expected):
    assert approval_is_current(approval, members, votes) is expected


def test_duplicate_frequency_increases_priority_without_inventing_urgency():
    base, _ = compute_priority('normal', 1, 0, False, duplicate_count=1)
    repeated, parts = compute_priority('normal', 1, 0, False, duplicate_count=4)
    assert repeated > base
    assert parts['duplicate_bonus'] > 0
    assert parts['severity'] == compute_priority('normal',1,0,False)[1]['severity']
    assert compute_priority('normal',1,0,False,duplicate_count=1000)[1]['duplicate_bonus'] == compute_priority('normal',1,0,False,duplicate_count=1001)[1]['duplicate_bonus']


def test_deadline_worker_processes_and_commits_without_twilio(monkeypatch):
    calls=[]
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,sql):calls.append('heartbeat')
    class Conn:
        def cursor(self):return Cursor()
    @contextmanager
    def connection():
        yield Conn()
        calls.append('commit')
    class Stop:
        stopped=False
        def is_set(self):return self.stopped
        def wait(self,seconds):
            assert seconds==60
            self.stopped=True
    monkeypatch.setattr(worker,'get_conn',connection)
    monkeypatch.setattr(worker,'close_due',lambda conn:calls.append('deadline_check'))
    worker.run(Stop())
    assert calls==['deadline_check','heartbeat','commit']
