"""After a restart she keeps the last turns (from the store), and a request cut by the restart is marked unanswered."""
import os
import sys
import tempfile
import time

os.environ["AURA_DB"] = os.path.join(tempfile.mkdtemp(), "aura.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import store  # noqa: E402
import engine  # noqa: E402


def main():
    store.task_state("1:t1", "running", text="pon vallenato en YouTube", source="voice")
    store.task_state("1:t1", "done", result="Puse el mix de vallenato.")
    store.task_state("1:t2", "running", text="no lo pauses, ya suena solo", source="voice")
    time.sleep(0.3)
    e = engine.Engine.__new__(engine.Engine)
    e.history, e.last_turn, e.log = [], 0.0, lambda *_: None
    e._seed_history()
    roles = [m["role"] for m in e.history]
    assert roles == ["user", "assistant", "user", "assistant"], e.history
    assert e.history[1]["content"] == "Puse el mix de vallenato."
    assert "reiniciaron" in e.history[3]["content"]
    assert 0 < time.monotonic() - e.last_turn < 60
    print("ok")


if __name__ == "__main__":
    main()
