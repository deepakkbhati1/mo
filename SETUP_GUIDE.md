# 🚀 QUICK SETUP GUIDE

Complete these steps in order to get your automation system running.

---

## Step 1️⃣ Install Dependencies

Open PowerShell in `d:\myOperator` and run:

```powershell
pip install -r requirements.txt
playwright install chromium
```

Expected output:

```
Successfully installed playwright, python-dotenv, requests
Downloading Chromium...
Chromium installed successfully
```

---

## Step 2️⃣ Configure Your Credentials

### 2a. Copy the .env template

```bash
cp .env.example .env
```

This creates `.env` file (never commit to git!)

### 2b. Edit `.env` with YOUR credentials

Open `.env` and fill in:

```
# MyOperator Credentials (your MyOperator account)
MYOPERATOR_PHONE=your_myoperator_phone_number
MYOPERATOR_PASSWORD=your_myoperator_password

# Admin Dashboard Credentials (your internal dashboard)
DASHBOARD_MOBILE=your_dashboard_mobile_number
DASHBOARD_PASSWORD=your_dashboard_password
```

**Example:**

```
MYOPERATOR_PHONE=9876543210
MYOPERATOR_PASSWORD=MySecurePassword123!

DASHBOARD_MOBILE=9876543210
DASHBOARD_PASSWORD=DashboardPassword456!
```

✅ Save the file.

---

## Step 3️⃣ Customize Configuration

Edit `custom_config.json` and update these sections:

### 3a. Your Dashboard URLs

Find these lines:

```json
"your_dashboard": {
  "login_url": "https://truckmitr.com/admin",
  "leads_url": "https://truckmitr.com/admin/leads",
```

Replace with YOUR dashboard URLs:

```json
"your_dashboard": {
  "login_url": "https://your-admin-dashboard.com/login",
  "leads_url": "https://your-admin-dashboard.com/leads",
```

### 3b. Your Team Members

Find this section:

```json
"team_members": [
  "Ankit Singh",
  "Raksha",
  "Pallvi",
  "Pooja Chaudhary",
  "Pawan"
]
```

Replace with YOUR team names:

```json
"team_members": [
  "Name 1",
  "Name 2",
  "Name 3"
]
```

### 3c. Default Lead Fields

If your dashboard needs different field values, update:

```json
"lead_submission": {
  "default_source": "TollFree",   // Change if needed
  "default_role": "Customer",     // Change if needed
  ...
}
```

✅ Save the file.

---

## Step 4️⃣ First-Time MyOperator Login

Run this command (opens browser):

```bash
python custom_monitor.py --login
```

**What happens:**

1. Browser opens MyOperator login page
2. Your phone + password are auto-filled
3. You see the **OTP prompt**
4. **You manually enter the OTP** (you receive via SMS/Email)
5. Login succeeds → Session saved to `myop_session.json`

**If OTP entry doesn't work:**

- Check your phone/email for the OTP code
- Type it in the browser carefully
- Press Enter/Submit in browser
- Return to terminal and press Enter

✅ You'll see: `✓ Session saved to myop_session.json`

---

## Step 5️⃣ First-Time Dashboard Login

Run this command (opens browser):

```bash
python custom_monitor.py --login-dashboard
```

**What happens:**

1. Browser opens YOUR dashboard login page
2. Your mobile + password are auto-filled
3. You may need to click Submit manually
4. Login succeeds → Session saved to `dashboard_session.json`

✅ You'll see: `✓ Dashboard session saved successfully`

---

## Step 6️⃣ Test Single Cycle

Before running continuously, test it once:

```bash
python custom_monitor.py --once
```

**What you should see:**

```
STEP 1: Connecting to MyOperator...
✓ Loaded saved MyOperator session
✓ Loaded call logs page
📋 Found 12 calls in current page
🔍 8 actionable calls (missed/voicemail)
✓ 5 new (non-duplicate) calls to process

STEP 2: Connecting to Admin Dashboard...
✓ Loaded saved dashboard session
Navigating to: https://your-dashboard.com/leads

STEP 3: Submitting 5 leads...
[1/5] Processing: 9876543210
✓ Lead submitted
...
✓ Cycle complete. 5 leads submitted.
```

If you see this → **Everything works!** ✅

---

## Step 7️⃣ Run Continuously

Start the automation system:

```bash
python custom_monitor.py
```

**Output:**

```
CYCLE #1 @ 2024-04-27 14:30:00
  STEP 1: Connecting to MyOperator...
  📋 Found 15 calls
  🔍 8 actionable calls
  STEP 2: Connecting to Admin Dashboard...
  STEP 3: Submitting 5 leads...
  ✓ Cycle complete. 5 leads submitted.

Next cycle in 45s...

CYCLE #2 @ 2024-04-27 14:31:30
  ...
```

**To stop:** Press `Ctrl+C`

---

## 📊 Monitoring

### View Live Logs

While running, you can view logs in another terminal:

```powershell
Get-Content logs\custom_monitor.log -Wait
```

### Check What Was Processed

View recently submitted calls:

```powershell
type processed_calls.json
```

### View Assignment State

See which team member is next:

```powershell
type assignment_state.json
```

---

## ⚙️ Advanced Options

### Custom Interval (Check every X seconds)

```bash
python custom_monitor.py --interval 60
```

Changes interval from 45 seconds to 60.

### Debug Mode (See Browser)

```bash
python custom_monitor.py --headed
```

Shows browser window while running (useful for debugging).

### View All Options

```bash
python custom_monitor.py --help
```

---

## ❌ Common Issues & Fixes

### Issue: "No saved session found"

**Error message:** `No MyOperator session found. Run: python custom_monitor.py --login`

**Fix:** Run login command:

```bash
python custom_monitor.py --login
```

---

### Issue: "Missing credentials in .env"

**Error message:** `Missing MyOperator credentials in .env`

**Fix:**

1. Check `.env` file exists
2. Edit `.env` and fill in all 4 credentials
3. Save the file
4. Try again

---

### Issue: OTP Entry Freezes

**Problem:** Browser doesn't accept OTP input

**Fix:**

1. Click in the OTP field in the browser
2. Type the OTP carefully (no spaces)
3. Click Submit button in the browser
4. Return to terminal and press Enter

---

### Issue: "Could not find [field] on dashboard form"

**Problem:** Selectors don't match your dashboard UI

**Fix:** Run in debug mode to inspect:

```bash
python custom_monitor.py --headed --once
```

Then:

1. Watch what happens
2. Open browser DevTools (F12)
3. Inspect the form fields
4. Edit selectors in `custom_dashboard_submitter.py` if needed
5. Re-run

---

### Issue: "Submission timed out"

**Problem:** Takes too long to submit

**Fix:** Increase timeout in `custom_config.json`:

```json
"your_dashboard": {
  "submit_timeout_ms": 30000  // Increased from 15000
}
```

---

## 📁 Files Created on First Run

After running `--login`, these files are created:

| File                      | Purpose                        |
| ------------------------- | ------------------------------ |
| `myop_session.json`       | MyOperator login session       |
| `dashboard_session.json`  | Dashboard login session        |
| `processed_calls.json`    | Prevents duplicate submissions |
| `assignment_state.json`   | Saves round-robin position     |
| `logs/custom_monitor.log` | Activity log                   |

**Keep these files!** They contain your session data and processing history.

---

## ✨ You're Ready!

Your automation system is now running.

**What happens next:**

- ✅ Every 45 seconds: Checks MyOperator for new missed calls
- ✅ Automatically deduplicates (no duplicates submitted)
- ✅ Assigns to team members in round-robin
- ✅ Submits to your admin dashboard
- ✅ Logs everything to `logs/custom_monitor.log`

---

## 📞 Need Help?

**Check logs first:**

```powershell
Get-Content logs\custom_monitor.log -Tail 20  # Last 20 lines
```

**Run in debug mode:**

```bash
python custom_monitor.py --headed --once
```

**Re-login if session expired:**

```bash
python custom_monitor.py --login-dashboard
```

---

**Happy automating! 🚀**
