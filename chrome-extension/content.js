(() => {
  const API_BASE = "http://127.0.0.1:8000";

  function setNativeValue(el, value) {
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, value);
    else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function findLabel(el) {
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.innerText.trim()) return lbl.innerText.trim();
    }
    const parentLbl = el.closest("label");
    if (parentLbl && parentLbl.innerText.trim()) return parentLbl.innerText.trim();
    const aria = el.getAttribute("aria-label") || el.getAttribute("placeholder");
    if (aria && aria.trim()) return aria.trim();
    const container = el.closest("div, fieldset, section, li");
    if (container) {
      const heading = container.querySelector("label, legend, span, p, h3, h4");
      if (heading && heading.innerText.trim().length > 3) return heading.innerText.trim().slice(0, 220);
    }
    return "";
  }

  function collectVisibleFields() {
    const modal = document.querySelector('[role="dialog"], .jobs-easy-apply-modal') || document.body;
    const inputs = Array.from(modal.querySelectorAll('textarea, input[type="text"], input:not([type])'));
    const fields = [];
    for (const el of inputs) {
      const rect = el.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      if (el.disabled || el.readOnly) continue;
      const label = findLabel(el);
      if (label && label.length >= 4) fields.push({ el, label });
    }
    return fields;
  }

  async function fillCurrentForm(pillBtn) {
    const fields = collectVisibleFields();
    if (!fields.length) {
      alert("shortlistd: No visible text questions found on this screen.");
      return;
    }
    const orig = pillBtn ? pillBtn.textContent : "";
    if (pillBtn) { pillBtn.textContent = "⏳ Filling..."; pillBtn.disabled = true; }
    try {
      const resp = await fetch(`${API_BASE}/api/answer-questions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          questions: fields.map(f => f.label),
          job_context: document.title || ""
        })
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const answers = data.answers || [];
      let filled = 0;
      fields.forEach((f, idx) => {
        const ans = answers[idx]?.answer;
        if (ans && !f.el.value.trim()) {
          setNativeValue(f.el, ans);
          f.el.style.outline = "2px solid #22c55e";
          filled++;
        }
      });
      if (pillBtn) pillBtn.textContent = `✓ Filled ${filled}/${fields.length}`;
      setTimeout(() => { if (pillBtn) pillBtn.textContent = orig || "✨ shortlistd Fill"; }, 2500);
    } catch (err) {
      alert("shortlistd: Make sure your local server is running at http://127.0.0.1:8000 (" + err.message + ")");
      if (pillBtn) pillBtn.textContent = orig || "✨ shortlistd Fill";
    } finally {
      if (pillBtn) pillBtn.disabled = false;
    }
  }

  function injectFloatingPill() {
    if (document.getElementById("shortlistd-fill-pill")) return;
    const btn = document.createElement("button");
    btn.id = "shortlistd-fill-pill";
    btn.type = "button";
    btn.textContent = "✨ shortlistd Fill";
    Object.assign(btn.style, {
      position: "fixed",
      bottom: "20px",
      right: "20px",
      zIndex: "2147483647",
      background: "#0f172a",
      color: "#38bdf8",
      border: "1px solid #38bdf8",
      borderRadius: "999px",
      padding: "10px 16px",
      fontSize: "13px",
      fontWeight: "600",
      fontFamily: "Inter, -apple-system, sans-serif",
      cursor: "pointer",
      boxShadow: "0 8px 24px rgba(0,0,0,0.35)"
    });
    btn.addEventListener("click", () => fillCurrentForm(btn));
    document.body.appendChild(btn);
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg?.action === "SHORTLISTD_FILL") {
      fillCurrentForm(document.getElementById("shortlistd-fill-pill")).then(() => sendResponse({ ok: true }));
      return true;
    }
  });

  injectFloatingPill();
})();
