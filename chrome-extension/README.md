# shortlistd Chrome Extension (v1.1)

Manual-trigger form helper that reads visible screening questions on LinkedIn, Greenhouse, Lever, Ashby, Workday, Naukri, IIMJobs, and Wellfound, and populates answers from your local `shortlistd` server (`qa_bank.yaml` + resume + optional LLM) while **you** review and click Submit.

## Install in Chrome (30 Seconds)
1. Make sure `shortlistd` is running locally (`python3 -m shortlistd.cli serve`).
2. Open `chrome://extensions` in Chrome and toggle **Developer mode** ON (top right).
3. Click **Load unpacked** and select this `chrome-extension/` folder.

Whenever you open an Easy Apply or ATS form, click the floating **✨ shortlistd Fill** pill in the bottom-right corner (or click the extension icon). Filled fields highlight in green for your review.
