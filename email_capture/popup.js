// Clicking the icon starts the listener on this PC if it is not already running (via the local helper).
const HOST = "com.beemine.email_listener";
const state = document.getElementById("state");
const toggle = document.getElementById("toggle");

function ask(action) {
  return new Promise((resolve) => {
    chrome.runtime.sendNativeMessage(HOST, { action }, (reply) => {
      if (chrome.runtime.lastError) resolve({ ok: false, error: chrome.runtime.lastError.message });
      else resolve(reply || { ok: false, error: "No reply" });
    });
  });
}

function showCount() {
  chrome.storage.session.get({ saved: 0 }, ({ saved }) => {
    document.getElementById("count").textContent = saved ? `${saved} new email(s) saved this session.` : "No new emails saved yet this session.";
  });
}
showCount();

function show(text, cls) { state.textContent = text; state.className = cls || ""; }

async function showRunning() {
  show("Listener is running. Emails are being saved.", "ok");
  toggle.textContent = "Stop";
  toggle.hidden = false;
  toggle.onclick = async () => {
    const r = await ask("stop");
    if (r.ok) { show("Listener stopped."); toggle.hidden = true; }
    else show(r.error || "Could not stop it.", "bad");
  };
}

(async () => {
  const r = await ask("start");
  if (r.ok) return showRunning();
  const missing = /not found|forbidden|Specified native messaging host/i.test(r.error || "");
  show(missing ? "The helper is not installed. Run install_native_host.py once (see the README)." : (r.error || "Could not start the listener."), "bad");
})();
