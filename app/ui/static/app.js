/* StripMag-Ozon Sync — client JS */

/**
 * Generic POST helper.
 * @param {string} url
 * @param {Object|null} body
 * @returns {Promise<Object>}
 */
async function apiPost(url, body = null) {
  const opts = { method: "POST", headers: { "Content-Type": "application/json" } };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  return res.json();
}

/**
 * Show a temporary result message near an element.
 * @param {string} elId  — container element id
 * @param {string} text
 * @param {boolean} ok
 */
function showResult(elId, text, ok = true) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.className = ok ? "result-msg result-msg--ok" : "result-msg result-msg--err";
  el.textContent = text;
  el.style.display = "";
  setTimeout(() => { el.style.display = "none"; }, 6000);
}

function escHtml(s) {
  if (!s) return "";
  const d = document.createElement("div");
  d.textContent = s;
  return d.innerHTML;
}
