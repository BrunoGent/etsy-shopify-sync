// Passes captured orders to the listener on this PC (email_server.py). Nothing goes to Etsy.
// The icon shows a running total of new emails saved since the browser started (the "small notification").
function addToBadge(saved) {
  if (!saved) return;
  chrome.storage.session.get({ saved: 0 }, ({ saved: total }) => {
    total += saved;
    chrome.storage.session.set({ saved: total });
    chrome.action.setBadgeBackgroundColor({ color: "#2e8b3d" });
    chrome.action.setBadgeText({ text: String(total) });
    chrome.action.setTitle({ title: `BeeMine Email Collector: ${total} new email(s) saved this session` });
  });
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || !Array.isArray(message.orders)) return;
  const orders = message.orders.map(({ order_id, buyer_id, email, name, inactive }) => ({ order_id, buyer_id, email, name, inactive: !!inactive }));
  fetch("http://127.0.0.1:8765/capture", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ orders: orders }),
  })
    .then((r) => r.ok ? r.json().catch(() => ({})) : Promise.reject(new Error("not ok")))
    .then((data) => { addToBadge(Number(data.new) || 0); sendResponse({ ok: true }); })
    .catch(() => sendResponse({ ok: false })); // listener not running: the page retries
  return true; // keep the channel open for the async reply
});
