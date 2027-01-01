import threading
from collections import Counter


class AISlots:
    """Limit simultaneous AI requests overall and per user, within this process."""

    def __init__(self, total, per_user):
        if total < 1 or per_user < 1:
            raise ValueError("AI request limits must be at least 1")
        self.total = total
        self.per_user = per_user
        self._lock = threading.Lock()
        self._active = Counter()

    def acquire(self, user_id):
        """Return None when a slot was taken, otherwise "user" or "global" for the limit reached."""
        with self._lock:
            if self._active[user_id] >= self.per_user:
                return "user"
            if self._active.total() >= self.total:
                return "global"
            self._active[user_id] += 1
            return None

    def release(self, user_id):
        with self._lock:
            if self._active[user_id] < 1:
                raise RuntimeError("AI slot released without being acquired")
            self._active[user_id] -= 1
            if not self._active[user_id]:
                del self._active[user_id]

    def active(self):
        with self._lock:
            return self._active.total()
