"""Canal de avisos hacia el panel (alertas, procesos terminados, Claude Code, "buscar movil").

El panel pide `/api/state?after=N` cada segundo y recibe los avisos con id mayor que N.
"""
import itertools
import threading
import time
from collections import deque

MAX_EVENTS = 100


class EventBus:
    def __init__(self):
        self._lock = threading.Lock()
        self._events = deque(maxlen=MAX_EVENTS)
        self._ids = itertools.count(1)

    def emit(self, kind, title, body="", level="info", **data):
        event = {"id": next(self._ids), "t": int(time.time() * 1000), "kind": kind,
                 "title": str(title)[:160], "body": str(body)[:400], "level": level}
        if data:
            event["data"] = data
        with self._lock:
            self._events.append(event)
        return event

    def last_id(self):
        with self._lock:
            return self._events[-1]["id"] if self._events else 0

    def since(self, after):
        with self._lock:
            return [dict(e) for e in self._events if e["id"] > after]
