r"""One-time setup so the BeeMine Email Collector extension can start the listener.

    python install_native_host.py              # install (writes to YOUR Windows user only, no admin needed)
    python install_native_host.py --uninstall  # remove it again

It writes two things:
  1. email_collector/native_host.bat and email_collector/native_host_manifest.json (this folder; git-ignored, they hold paths)
  2. one registry value: HKEY_CURRENT_USER\Software\Google\Chrome\NativeMessagingHosts\com.beemine.email_listener
     pointing at that manifest. Only this extension (its fixed ID) is allowed to use it.
"""
import json
import sys
import winreg
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "com.beemine.email_listener"


def extension_id(folder):
    """The ID Chrome gives an unpacked extension: it comes from the folder's full path (sha256, letters a-p).
    So if this folder is ever moved or renamed, the ID changes: run this installer again and Load unpacked again."""
    import hashlib
    digest = hashlib.sha256(str(folder).encode("utf-16-le")).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


EXTENSION_ID = extension_id(HERE)
KEY = rf"Software\Google\Chrome\NativeMessagingHosts\{NAME}"
BAT = HERE / "native_host.bat"
MANIFEST = HERE / "native_host_manifest.json"


def install():
    BAT.write_text(f'@echo off\r\n"{sys.executable}" "{HERE / "native_host.py"}"\r\n', encoding="utf-8")
    MANIFEST.write_text(json.dumps({
        "name": NAME,
        "description": "Starts the BeeMine email listener on this PC",
        "path": str(BAT),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{EXTENSION_ID}/"],
    }, indent=2), encoding="utf-8")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, str(MANIFEST))
    print(f"Installed. Registry: HKCU\\{KEY}\n  -> {MANIFEST}\nAllowed extension ID: {EXTENSION_ID}")


def uninstall():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        print("Registry entry removed.")
    except FileNotFoundError:
        print("No registry entry was installed.")
    for f in (BAT, MANIFEST):
        f.unlink(missing_ok=True)


if __name__ == "__main__":
    uninstall() if "--uninstall" in sys.argv else install()
