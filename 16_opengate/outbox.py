"""
The site side: a store-and-forward queue.

A site writes every event to this queue on its own disk first, then sends. If the cloud is unreachable the
events wait. Events the cloud has acknowledged are kept a while longer, because after a failover the new
region may hold less than the old one acknowledged, and the site has to be able to send those again.
"""

import json
import sqlite3

SETUP = """
CREATE TABLE IF NOT EXISTS outbox (seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, ts TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT OR IGNORE INTO state VALUES ('last', 0), ('acknowledged', 0);
"""


class QueueReset(Exception):
    """The cloud holds more events from this site than the queue has ever numbered. The queue's disk was lost or
    replaced and its numbering started again, so anything it sends now would be taken for an old event."""


class Outbox:
    def __init__(self, site_id, path=":memory:", keep=5000):
        """`keep` is how many acknowledged events stay on disk in case they have to be sent again."""
        self.site_id, self.keep = site_id, keep
        self.db = sqlite3.connect(path)
        self.db.executescript(SETUP)
        self.resent = 0

    def _state(self, name):
        return self.db.execute("SELECT value FROM state WHERE name = ?", (name,)).fetchone()[0]

    @property
    def acknowledged(self):
        return self._state("acknowledged")

    def add(self, kind, ts, body):
        """Queue one event and return its number. The number and the event are saved together."""
        with self.db:
            seq = self._state("last") + 1
            self.db.execute("INSERT INTO outbox VALUES (?, ?, ?, ?)", (seq, kind, ts, json.dumps(body)))
            self.db.execute("UPDATE state SET value = ? WHERE name = 'last'", (seq,))
        return seq

    def waiting(self):
        """Events not yet acknowledged by the cloud."""
        return self._state("last") - self.acknowledged

    def oldest(self):
        """The lowest event number still on disk. One past the last number if the queue is empty."""
        row = self.db.execute("SELECT MIN(seq) FROM outbox").fetchone()
        return row[0] if row[0] is not None else self._state("last") + 1

    def batch(self, size):
        rows = self.db.execute("SELECT seq, kind, ts, body FROM outbox WHERE seq > ? ORDER BY seq LIMIT ?", (self.acknowledged, size))
        return [{"seq": seq, "kind": kind, "ts": ts, "body": json.loads(body)} for seq, kind, ts, body in rows]

    def flush(self, send, size=500):
        """Send what is waiting, in order, until it is all acknowledged or the cloud cannot be reached.

        `send(site_id, events, oldest)` returns the last event number the cloud holds, or raises ConnectionError.
        The answer is taken as the truth even when it is lower than before. Returns True if nothing is waiting.

        With nothing waiting it still sends one empty batch, to hear what the cloud holds. A quiet site would
        otherwise never learn that a new region has less than the old one acknowledged."""
        asked = False
        while True:
            events = self.batch(size)
            if not events and asked:
                break
            before = self.acknowledged
            try:
                held = send(self.site_id, events, self.oldest())
            except ConnectionError:
                return False
            asked = True
            if held > self._state("last"):
                raise QueueReset(f"the cloud holds event {held} from site {self.site_id}, and this queue has only numbered {self._state('last')}")
            if held < before:
                self.resent += before - held
            with self.db:
                self.db.execute("UPDATE state SET value = ? WHERE name = 'acknowledged'", (held,))
            if events and held == before:
                return False  # the cloud took nothing and asked for nothing older: stop, and try again later
        with self.db:
            self.db.execute("DELETE FROM outbox WHERE seq <= ?", (self.acknowledged - self.keep,))
        return True
