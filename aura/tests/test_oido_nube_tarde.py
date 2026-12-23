"""A turn the local model heard no words in waits longer for the cloud's text: it is not lost when the PC is busy."""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ear_worker as ew  # noqa: E402

assert ew.CloudSTT.wait_for("Hola, Artemis.") == ew.CloudSTT.DEADLINE
assert ew.CloudSTT.wait_for("") == ew.CloudSTT.LATE == ew.CloudSTT.wait_for(None) == ew.CloudSTT.wait_for("  ")
f = ew._Future()


def late():
    time.sleep(ew.CloudSTT.DEADLINE + 0.7)
    f.text = "pon la música"
    f.done.set()


threading.Thread(target=late, daemon=True).start()
assert f.wait(ew.CloudSTT.wait_for("")) == "pon la música"
g = ew._Future()
assert g.wait(0.2) is None
print("ok")
