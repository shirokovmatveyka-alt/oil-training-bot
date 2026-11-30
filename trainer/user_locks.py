"""Serialize mutations for the same participant, without blocking other users."""
from contextlib import contextmanager
import threading
_locks={}
_registry=threading.Lock()
@contextmanager
def users(*uids):
    with _registry:locks=[_locks.setdefault(u,threading.RLock()) for u in sorted(set(str(v) for v in uids if v is not None))]
    for lock in locks:lock.acquire()
    try:yield
    finally:
        for lock in reversed(locks):lock.release()
