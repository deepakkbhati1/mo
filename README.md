# MyOperator Call Log Monitor

A **production-ready, headless Python automation system** using Playwright to
continuously monitor MyOperator call logs, extract missed calls / voicemails,
assign them to telecallers, and submit them into the **TruckMitr admin dashboard
via browser automation** — no API, no webhook used anywhere.

---

## 📁 Project Structure

```
d:\myOperator\
├── monitor.py               ← Main entry point / orchestrator loop
├── session_manager.py       ← MyOperator login (ID → Password → OTP), session save/restore
├── scraper.py               ← Call log page navigation + DOM table extraction
├── deduplication.py         ← SHA-256 session ID generation + duplicate prevention
├── assignment.py            ← Round-robin telecaller assignment engine
├── truckmitr_submitter.py   ← TruckMitr dashboard browser automation (lead submission)
├── logger_config.py         ← Structured logging (console + rotating file)
├── config.json              ← All runtime settings (edit this!)
├── .env                     ← Credentials (never commit to git!)
├── requirements.txt         ← Python dependencies
├── ecosystem.config.js      ← PM2 background service config
├── myoperator-monitor.service ← Systemd service (Linux)
│
├── storage.json             ← Auto-created: MyOperator browser session
├── truckmitr_session.json   ← Auto-created: TruckMitr browser session
├── processed_ids.json       ← Auto-created: deduplication store
├── assignment_state.json    ← Auto-created: round-robin index
└── logs/
    └── monitor.log          ← Auto-created: rotating log file
```

---

## ⚡ Quick Start

### Step 1 — Install Dependencies

```bash
cd d:\myOperator

pip install -r requirements.txt
playwright install chromium
```

### Step 2 — Configure Credentials

Edit `.env`:

```env
# MyOperator (OTP will be prompted automatically)
MO_USERNAME=your_myoperator_id@example.com
MO_PASSWORD=your_myoperator_password

# TruckMitr Dashboard
TM_USERNAME=your_truckmitr_mobile_number
TM_PASSWORD=your_truckmitr_password
```

### Step 3 — Configure Settings

Edit `config.json`:
- **`telecallers`** — Add your actual team member names
- **`truckmitr.login_url`** — TruckMitr admin login URL
- **`truckmitr.leads_url`** — TruckMitr leads/create page URL
- **`scraping.interval_seconds`** — Polling interval (30–120 seconds)

### Step 4 — First-Time Login (Two Sessions)

You need to log in once to each platform to save the sessions:

```bash
# Step 4a — MyOperator (opens browser → auto-fills ID + password → prompts you for OTP)
python monitor.py --login

# Step 4b — TruckMitr (opens browser → auto-fills credentials)
python monitor.py --login-tm
```

> ✅ Both sessions are saved to disk. You only need to do this once.
> Sessions persist across restarts until they expire.

### Step 5 — Run in Background

```bash
# Headless background run (normal production mode)
python monitor.py

# Single cycle test (scrape + submit once)
python monitor.py --once

# Debug with visible browser windows
python monitor.py --headed

# Custom polling interval
python monitor.py --interval 60
```

---

## 🔄 How the Login Flow Works

### MyOperator (3-step with OTP)

```
monitor.py --login
  │
  ├─ Opens Chrome (headed)
  ├─ Fills your ID automatically
  ├─ Fills your password automatically
  ├─ Clicks Login → MyOperator sends OTP
  ├─ Terminal: "Enter OTP:" ← you type it here
  ├─ Script types OTP into browser + submits
  └─ Session saved to storage.json ✔
```

### TruckMitr (mobile/password, no OTP)

```
monitor.py --login-tm
  │
  ├─ Opens Chrome (headed)
  ├─ Fills email + password automatically
  ├─ Submits → waits for dashboard
  └─ Session saved to truckmitr_session.json ✔
```

---

## 🔁 Background Service Setup

### PM2 (Recommended — Windows & Linux)

```bash
npm install -g pm2
pm2 start ecosystem.config.js
pm2 status
pm2 logs myoperator-monitor --lines 50
pm2 startup && pm2 save          # Auto-start on system reboot
```

### Systemd (Linux)

```bash
sudo cp myoperator-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now myoperator-monitor
journalctl -u myoperator-monitor -f
```

---

## 📊 What Happens Each Cycle (every 45s)

```
1. Validate MyOperator session (auto re-login + OTP if expired)
2. Navigate to https://app.myoperator.co/call-logs
3. Wait for call table to render
4. Scrape rows → phone number, timestamp, status
5. Filter: keep only "missed" and "voicemail" calls
6. For each new record:
   a. Generate session_id = SHA-256(phone + timestamp)
   b. Check deduplication store → skip if already submitted
   c. Assign telecaller via round-robin (persisted across restarts)
   d. Detect repeat callers → flag as PRIORITY
   e. Submit to TruckMitr dashboard (browser automation, with retry)
   f. Mark as processed in processed_ids.json
7. Sleep until next cycle
```

---

## 🔧 Configuration Reference (`config.json`)

| Key | Description | Default |
|-----|-------------|---------|
| `myoperator.call_logs_url` | MyOperator call logs page | `https://app.myoperator.co/call-logs` |
| `myoperator.otp_required` | Flag for OTP login (always true) | `true` |
| `truckmitr.login_url` | TruckMitr admin login URL | Update required |
| `truckmitr.leads_url` | TruckMitr leads listing/create URL | Update required |
| `truckmitr.session_file` | TruckMitr session save path | `truckmitr_session.json` |
| `scraping.interval_seconds` | Seconds between cycles | `45` |
| `scraping.max_rows_per_run` | Max rows to scrape per cycle | `100` |
| `scraping.headless` | Invisible browser | `true` |
| `telecallers` | List of telecaller names | Edit required |
| `submission.max_retries` | Retry attempts for TruckMitr form | `3` |
| `filters.call_statuses` | Statuses to process | `["missed","voicemail"]` |
| `filters.priority_repeat_threshold` | Calls to flag as priority | `2` |

---

## 🛡️ Error Handling

| Scenario | Behavior |
|----------|----------|
| MyOperator session expired | Opens headed browser for OTP re-login |
| Page load timeout | Retries with page reload |
| Table not found | Scroll to trigger lazy load, retry |
| TruckMitr form submit fails | Retries up to 3× with 5s delay |
| TruckMitr session expired | Auto re-logs in during next submission |
| 5 consecutive scrape errors | Recreates MyOperator browser context |
| SIGINT / SIGTERM | Graceful shutdown, all state persisted |

---

## 📝 Log Output

```
2024-04-25 10:30:00 | INFO     | ... | Cycle #1 starting
2024-04-25 10:30:02 | INFO     | ... | Scraped 23 call records. Filtering…
2024-04-25 10:30:03 | INFO     | ... | 🔴 PRIORITY: +91987... called 3× → Rahul Sharma
2024-04-25 10:30:04 | INFO     | ... | ✅ Lead submitted to TruckMitr: +91987... → Rahul Sharma [missed_call]
2024-04-25 10:30:05 | INFO     | ... | Cycle done → submitted=2, duplicates=18, skipped=3
```

Logs rotate at **5 MB**, keeping **5 backups**.

---

## ⚠️ Troubleshooting

**`No session file (storage.json) found`**  
→ Run `python monitor.py --login`

**`No TruckMitr session found`**  
→ Run `python monitor.py --login-tm`

**OTP never arrives**  
→ Check your registered MyOperator mobile number. The OTP prompt in terminal waits 2 minutes.

**TruckMitr form fields not found**  
→ Run `python monitor.py --headed` to open the browser visually.  
→ Inspect the lead form in your TruckMitr dashboard and update selectors in `truckmitr_submitter.py` → `field_map`.

**Call log table not detected**  
→ Run `python monitor.py --headed` to inspect. Update selectors in `scraper.py` → `TABLE_CONTAINER_SELECTORS`.

---

## 🔒 Security

- Never commit `.env`, `storage.json`, or `truckmitr_session.json` to git
- Add all three to `.gitignore`
- Session files contain full browser cookies — treat like passwords
