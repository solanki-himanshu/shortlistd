(async () => {
  const st = document.getElementById("st");
  try {
    const r = await fetch("http://127.0.0.1:8000/api/status");
    const d = await r.json();
    st.textContent = `Connected ✓ · LLM: ${d.llm_provider} · Jobs: ${d.total_jobs}`;
  } catch {
    st.textContent = "Server offline — run: python3 -m shortlistd.cli serve";
  }

  document.getElementById("fillBtn").addEventListener("click", async () => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.id) {
      chrome.tabs.sendMessage(tab.id, { action: "SHORTLISTD_FILL" });
      window.close();
    }
  });
})();
