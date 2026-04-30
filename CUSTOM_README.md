# 🚀 MyOperator → Admin Dashboard Automation System

A **headless Python automation system** that continuously monitors your MyOperator call logs, detects missed calls and voicemails, automatically assigns them to your internal team members using round-robin, and submits them to your admin dashboard via browser automation.

**No API keys. No webhooks. Just browser automation.**

---

## 📋 Features

✅ **Automatic Call Monitoring** — Continuously scrapes MyOperator call logs every 45 seconds  
✅ **Smart Filtering** — Detects only missed calls and voicemails  
✅ **Phone Number Normalization** — Handles +91, 0-prefix, spaces automatically  
✅ **Deduplication** — Prevents duplicate submissions using SHA-256 call IDs  
✅ **Round-Robin Assignment** — Automatically distributes calls to your team  
✅ **Admin Dashboard Submission** — Submits leads via browser automation  
✅ **Persistent Sessions** — Saves login sessions to avoid repeated logins  
✅ **Graceful Error Handling** — Retries on failure with configurable attempts  
✅ **Structured Logging** — Both console and rotating file logs  
✅ **Customizable Config** — Edit `custom_config.json` for your needs

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│         custom_monitor.py (Main Orchestrator)           │
└──────────────────────┬──────────────────────────────────┘
                       │
       ┌───────────────┼───────────────┐
       ▼               ▼               ▼
   ┌─────────┐   ┌──────────┐   ┌──────────────┐
   │ MyOp    │   │ Scraper  │   │ Dedup &      │
   │ Session │   │ & Extract│   │ Assignment   │
   └─────────┘   └──────────┘   └──────────────┘
       │               │               │
       └───────────────┼───────────────┘
                       ▼
           ┌───────────────────────┐
           │ Dashboard Submitter   │
           │ (Login + Form Filling)│
           └───────────────────────┘
```

### 📁 File Structure

| File                            | Purpose                                 |
| ------------------------------- | --------------------------------------- |
| `custom_monitor.py`             | Main orchestration script               |
| `custom_config.json`            | Configuration (URLs, team, filters)     |
| `custom_logger.py`              | Logging setup (console + file)          |
| `custom_myop_session.py`        | MyOperator login & session management   |
| `custom_myop_scraper.py`        | Call log extraction from table          |
| `custom_dedup.py`               | Deduplication using SHA-256             |
| `custom_assignment.py`          | Round-robin team assignment             |
| `custom_dashboard_submitter.py` | Dashboard login & lead submission       |
| `.env`                          | Your credentials (never commit to git!) |
| `.env.example`                  | Template for .env                       |
| `logs/custom_monitor.log`       | Auto-created log file                   |
| `myop_session.json`             | Auto-created: MyOperator session        |
| `dashboard_session.json`        | Auto-created: Dashboard session         |
| `processed_calls.json`          | Auto-created: Deduplication store       |
| `assignment_state.json`         | Auto-created: Round-robin index         |

---

## ⚡ Quick Start

### Step 1: Install Dependencies

```bash
cd d:\myOperator

pip install -r requirements.txt
playwright install chromium
```

### Step 2: Configure Credentials

Copy `.env.example` to `.env` and fill in YOUR credentials:

```bash
# .env
MYOPERATOR_PHONE=your_myop_phone
MYOPERATOR_PASSWORD=your_myop_password

DASHBOARD_MOBILE=your_dashboard_mobile
DASHBOARD_PASSWORD=your_dashboard_password
```

**⚠️ Never commit `.env` to git!**

### Step 3: Customize Configuration

Edit `custom_config.json`:

```json
{
  "your_dashboard": {
    "login_url": "https://your-admin-dashboard.com/login",
    "leads_url": "https://your-admin-dashboard.com/leads"
  },
  "assignment": {
    "team_members": [
      "Ankit Singh",
      "Raksha",
      "Pallvi",
      "Pooja Chaudhary",
      "Pawan"
    ]
  },
  "scraping": {
    "interval_seconds": 45
  }
}
```

### Step 4: First-Time Login

**MyOperator:**

```bash
python custom_monitor.py --login
```

This will:

1. Open MyOperator login page in a browser
2. You enter credentials (auto-filled)
3. **You manually enter OTP**
4. Session is saved to `myop_session.json`

**Admin Dashboard:**

```bash
python custom_monitor.py --login-dashboard
```

This will:

1. Open your dashboard login page
2. You enter credentials (auto-filled)
3. Session is saved to `dashboard_session.json`

### Step 5: Run the Automation

```bash
# Continuous monitoring (every 45 seconds)
python custom_monitor.py

# Single test cycle
python custom_monitor.py --once

# Debug mode (visible browser)
python custom_monitor.py --headed

# Custom interval (every 60 seconds)
python custom_monitor.py --interval 60
```

---

## 📖 How It Works

### Workflow

1. **📱 Connect to MyOperator** → Load saved session (headless)
2. **📊 Scrape Call Logs** → Extract phone, timestamp, status from table
3. **🔍 Filter Calls** → Keep only missed calls & voicemails
4. **♻️ Deduplicate** → Check against `processed_calls.json` (SHA-256 hashes)
5. **👥 Assign Team** → Round-robin distribute to next team member
6. **🎯 Login Dashboard** → Restore saved session or authenticate
7. **📝 Fill Lead Form** → Mobile, Source, Assigned To, Role
8. **✅ Submit Lead** → Click submit button + retry on failure
9. **💾 Save State** → Mark call as processed + save assignment index

### Data Flow

```
MyOperator Call Log (table)
    ↓
{phone, timestamp, status}
    ↓
Normalize phone (+91 9876543210 → 9876543210)
    ↓
Filter (missed/voicemail)
    ↓
Generate call_id = SHA-256(normalized_phone + timestamp)
    ↓
Check processed_calls.json (duplicate?)
    ↓
Assign to team_member (round-robin)
    ↓
Create LeadData object
    ↓
Submit to dashboard
    ↓
Mark as processed + save state
```

**Phone Normalization Handles:**

- `+91 9876543210` → `9876543210`
- `+919876543210` → `9876543210`
- `09876543210` → `9876543210`
- `9876543210` → `9876543210`
- Removes spaces, dashes, parentheses automatically

---

## 🔧 Configuration Details

### custom_config.json

```json
{
  "myoperator": {
    "base_url": "https://in.app.myoperator.com",
    "call_logs_url": "https://in.app.myoperator.com/logs",
    "page_load_timeout_ms": 30000
  },
  "your_dashboard": {
    "login_url": "https://truckmitr.com/admin",
    "leads_url": "https://truckmitr.com/admin/leads",
    "submit_timeout_ms": 15000
  },
  "scraping": {
    "interval_seconds": 45,
    "max_rows_per_run": 50,
    "headless": true
  },
  "assignment": {
    "team_members": ["Ankit", "Raksha", "Pallvi", "Pooja", "Pawan"],
    "state_file": "assignment_state.json"
  },
  "lead_submission": {
    "default_source": "TollFree",
    "default_role": "Customer",
    "retry_max": 3,
    "retry_delay_seconds": 5
  },
  "logging": {
    "level": "INFO",
    "log_file": "logs/custom_monitor.log"
  }
}
```

**Key Settings:**

| Setting            | Purpose                                              |
| ------------------ | ---------------------------------------------------- |
| `interval_seconds` | How often to check for new calls (45 = every 45 sec) |
| `max_rows_per_run` | Max calls to process per cycle (prevents overload)   |
| `headless`         | Set to `false` to see browser window (debugging)     |
| `team_members`     | List of people who receive call assignments          |
| `default_source`   | What to fill in "Source" field (e.g., "TollFree")    |
| `default_role`     | What to fill in "Role" field (e.g., "Customer")      |
| `retry_max`        | How many times to retry failed submissions           |

---

## 📊 Logs

View logs in real-time:

```bash
# Windows
type logs\custom_monitor.log

# Or follow live
Get-Content logs\custom_monitor.log -Wait
```

Log entries include:

- Timestamp
- Log level (INFO, WARNING, ERROR)
- Function name
- Message

Example:

```
[2024-04-27 14:30:45] [INFO] STEP 1: Connecting to MyOperator...
[2024-04-27 14:30:47] [INFO] ✓ Loaded saved MyOperator session
[2024-04-27 14:30:50] [INFO] ✓ Loaded call logs page
[2024-04-27 14:30:52] [INFO] 📋 Found 15 calls in current page
[2024-04-27 14:30:52] [INFO] 🔍 8 actionable calls (missed/voicemail)
[2024-04-27 14:30:52] [INFO] ✓ 5 new (non-duplicate) calls to process
```

---

## 🔐 Security & Privacy

- ✅ **Credentials in `.env` only** (never in code)
- ✅ **Sessions saved locally** (browser cookies)
- ✅ **Processed calls hashed** (SHA-256, not plaintext)
- ✅ **No external API calls** (direct browser automation)
- ✅ **Logs may contain numbers** (redact if sharing)

**Never commit to git:**

```
.env
*.json (session files)
logs/
```

---

## ❌ Troubleshooting

### "No saved session found"

**Error:** `No MyOperator session found. Run: python custom_monitor.py --login`

**Fix:** Run the login command first

```bash
python custom_monitor.py --login
```

### "Could not find [field] on form"

**Possible causes:**

1. Dashboard UI changed (selectors outdated)
2. You're not logged in (session expired)

**Fix:**

```bash
# Re-login to refresh session
python custom_monitor.py --login-dashboard
```

### "No calls found"

**Possible causes:**

1. No missed calls on MyOperator
2. All calls were already processed
3. Table selector doesn't match current UI

**Debug:**

```bash
# Run with visible browser to inspect
python custom_monitor.py --headed
```

### "Submission timed out"

Increase timeout in `custom_config.json`:

```json
"your_dashboard": {
  "submit_timeout_ms": 30000  // Changed from 15000
}
```

### OTP Not Working

MyOperator OTP must be entered manually (no automation possible):

1. Check your phone/email for OTP
2. Type it in the browser window
3. Return to terminal and press Enter

---

## 📈 Deployment Options

### 1. **Windows Task Scheduler** (Recommended for Windows)

Create a batch file `start_monitor.bat`:

```batch
@echo off
cd d:\myOperator
python custom_monitor.py
pause
```

Then schedule it in Windows Task Scheduler to run every 45 seconds.

### 2. **PM2** (If you have Node.js)

Create `pm2.config.js`:

```javascript
module.exports = {
  apps: [
    {
      name: "myop-monitor",
      script: "custom_monitor.py",
      interpreter: "python",
      autorestart: true,
      max_memory_restart: "300M",
    },
  ],
};
```

Then:

```bash
pm2 start pm2.config.js
pm2 logs myop-monitor
pm2 delete myop-monitor  # to stop
```

### 3. **As a Background Process**

Just run in terminal:

```bash
python custom_monitor.py
```

Press `Ctrl+C` to stop gracefully.

---

## 🐛 Debug Mode

Run with visible browser to inspect form elements:

```bash
python custom_monitor.py --headed
```

This helps you:

- See what the scraper extracts
- Verify form filling
- Identify selector issues
- Debug dashboard layout changes

---

## 📝 CLI Commands

```bash
python custom_monitor.py --login              # MyOperator login
python custom_monitor.py --login-dashboard    # Dashboard login
python custom_monitor.py                      # Run continuously
python custom_monitor.py --once               # Single cycle
python custom_monitor.py --headed             # Debug (visible)
python custom_monitor.py --interval 60        # Custom interval (seconds)
python custom_monitor.py --version            # Show version
python custom_monitor.py --help               # Show all options
```

---

## 📦 What Gets Created

On first run, these files are auto-created:

| File                      | Contents                             |
| ------------------------- | ------------------------------------ |
| `myop_session.json`       | MyOperator browser session (cookies) |
| `dashboard_session.json`  | Dashboard browser session (cookies)  |
| `processed_calls.json`    | SHA-256 hashes of submitted calls    |
| `assignment_state.json`   | Current round-robin index            |
| `logs/custom_monitor.log` | Activity log (rotating)              |

**⚠️ Keep these files!** They store your sessions and prevent duplicates.

---

## 🔄 Round-Robin Assignment

Your team members are assigned in order:

```
Cycle 1 → Ankit Singh
Cycle 2 → Raksha
Cycle 3 → Pallvi
Cycle 4 → Pooja Chaudhary
Cycle 5 → Pawan
Cycle 6 → Ankit Singh (loops back)
```

The current index is saved in `assignment_state.json`, so it survives restarts.

---

## 📞 Support

If something breaks:

1. **Check the logs** → `logs/custom_monitor.log`
2. **Run in debug mode** → `python custom_monitor.py --headed`
3. **Verify config** → Open `custom_config.json` and check URLs
4. **Test selectors** → Open browser DevTools (F12) and inspect form elements
5. **Re-login** → Try `python custom_monitor.py --login-dashboard`

---

## 📄 License & Credits

Built for automation of manual call assignment workflows.  
Requires Python 3.8+, Playwright, and python-dotenv.

---

## ✨ Next Steps

1. ✅ Install dependencies
2. ✅ Create `.env` with your credentials
3. ✅ Edit `custom_config.json` with your dashboard URL & team
4. ✅ Run `python custom_monitor.py --login` (MyOperator)
5. ✅ Run `python custom_monitor.py --login-dashboard` (Your dashboard)
6. ✅ Run `python custom_monitor.py --once` (test single cycle)
7. ✅ Run `python custom_monitor.py` (continuous monitoring)

---

**You're all set! 🚀**

Let me know if you need help customizing the selectors for your dashboard.
