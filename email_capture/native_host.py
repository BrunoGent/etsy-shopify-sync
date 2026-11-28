"""Chrome Native Messaging helper for the BeeMine Email Collector extension.

Chrome starts this when you click the extension's icon. It can do exactly three things and nothing else:
  status -> is the listener (email_server.py) running on this PC?
  start  -> start the listener in the background if it is not already running
  stop   -> stop a listener that THIS helper started (it never touches one started from the Beemine window)
It never runs anything the web or the extension sends it. Installed by install_native_host.py.
"""
import json
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYNC = HERE.parent
PID_FILE = HERE / "listener.pid"
HOST, PORT = "127.0.0.1", int(os.environ.get("BEEMINE_LISTENER_PORT", "8765"))   # env var: tests only


def read_message():
    raw = sys.stdin.buffer.read(4)
    if len(raw) < 4:
        return None
    size = struct.unpack("<I", raw)[0]
    return json.loads(sys.stdin.buffer.read(size).decode("utf-8"))


def send_message(obj):
    data = json.dumps(obj).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(data)) + data)
    sys.stdout.buffer.flush()


def is_running():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


def start():
    if is_running():
        return {"ok": True, "status": "already_running"}
    flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else python)
    proc = subprocess.Popen([exe, "email_server.py"], cwd=str(SYNC), creationflags=flags,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    for _ in range(20):                       # up to ~4 seconds for it to start listening
        if is_running():
            return {"ok": True, "status": "started"}
        if proc.poll() is not None:
            break
        import time
        time.sleep(0.2)
    return {"ok": False, "status": "failed", "error": "The listener did not start. Start it from the Beemine window to see why."}


def stop():
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return {"ok": False, "status": "not_ours",
                "error": "This listener was not started from the extension, so close it where you started it."}
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        PID_FILE.unlink()
    except OSError:
        pass
    return {"ok": True, "status": "stopped"}


def main():
    message = read_message() or {}
    action = message.get("action")
    if action == "status":
        send_message({"ok": True, "status": "running" if is_running() else "stopped"})
    elif action == "start":
        send_message(start())
    elif action == "stop":
        send_message(stop())
    else:
        send_message({"ok": False, "status": "unknown_action"})


if __name__ == "__main__":
    main()
