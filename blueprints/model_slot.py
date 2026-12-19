import threading
import time
from contextlib import contextmanager

_slot_lock = threading.RLock()
_unloaders = {}
_active_model = None
_thread_state = threading.local()


def register_model(name, unloader):
    _unloaders[name] = unloader


def get_active_model():
    return _active_model


def _eject_all_except(name):
    for other, unloader in list(_unloaders.items()):
        if other == name:
            continue
        try:
            unloader()
        except Exception as exc:
            print(f"[Model Eject Warning] {other}: {exc}")


def _switch_to(name):
    global _active_model
    if _active_model != name:
        started = time.time()
        _eject_all_except(name)
        if _active_model is not None:
            print(f"-> Ejected {_active_model}, switching to {name} ({time.time() - started:.1f}s)")
        _active_model = name


@contextmanager
def use_model(name):
    with _slot_lock:
        stack = getattr(_thread_state, "stack", None)
        if stack is None:
            stack = []
            _thread_state.stack = stack
        _switch_to(name)
        stack.append(name)
        try:
            yield
        finally:
            stack.pop()
            if stack and stack[-1] != name:
                _switch_to(stack[-1])


def eject_all():
    global _active_model
    with _slot_lock:
        _eject_all_except(None)
        _active_model = None
