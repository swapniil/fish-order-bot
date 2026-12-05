# WhatsApp Fish Order Bot (PoC)

Hotels message your WhatsApp number, pick fish → cleaning style → kg, and can view, change or
confirm their order until **11:00 PM IST**. At 11:00 PM orders lock. By **11:30 PM** you get a PDF
on WhatsApp (email is optional and off by default) with:

1. **Market purchase**: total kg per fish, with the cleaning-style split (e.g. Pomfret 3 kg = Head cut 1 + Full cut 2)
2. **Cleaning list**: kg per fish and style
3. **Hotel-wise delivery**: each hotel's items, flagged if the hotel didn't press *Confirm*

Hotels need nothing installed. Optional 10:30 PM reminder to hotels that haven't ordered.

## What hotels see

```
Hotel: Hi
Bot:   Hello Hotel Mayur 🙏  Place or change today's fish order until 11:00 PM.   [Menu]
         Add fish · View my order · Change / remove item · Confirm order · Cancel whole order
Hotel: (Add fish) → Pomfret (पापलेट) → [Head cut] [Full cut] → "2"
Bot:   ✅ Added: Pomfret (Head cut) – 2 kg      [Add more fish] [View order] [Confirm order]
```

Typed words also work: `hi`, `view`, `edit`, `confirm`, `cancel`. Picking the same fish and style
again replaces the quantity. After 11 PM: "Orders for today are closed".

**Owner commands** (from the owner's WhatsApp number): `summary` (totals so far), `report` (PDF now),
`close now`, `owner` (help).

---

## Setup (about 45 minutes, all free tiers)

> **Never paste tokens, passwords or secrets into a chat.** Put them only in the hosting dashboard's
> environment variables.

### 1. Meta WhatsApp app (test number)
1. In [developers.facebook.com](https://developers.facebook.com/apps) → your app → **WhatsApp → API Setup**,
   add up to **5 recipient phone numbers** (your own + test hotels) and verify each with the code WhatsApp sends.
   The test number can only message these 5.
2. **Permanent token** (the temporary one expires in 24h):
   Meta Business Suite → **Business settings → Users → System users → Add** (role *Admin*) →
   **Assign assets**: your app (full control) and your WhatsApp account (full control) →
   **Generate new token** → choose the app, expiry **Never**, permissions
   `whatsapp_business_messaging` and `whatsapp_business_management`. Copy it straight into `WA_TOKEN` in step 5.
3. **App secret**: App → **App settings → Basic → App secret** → goes into `WA_APP_SECRET`.

### 2. Google Sheet for fish and hotels
Create a Google Sheet with two tabs (copy from `data/fish.csv` and `data/hotels.csv`):

| Tab **Fish** | | | |
|---|---|---|---|
| fish | marathi | cuts | active |
| Pomfret | पापलेट | Head cut \| Full cut | yes |
| Rawas | रावस | Full cut | yes |

| Tab **Hotels** | | |
|---|---|---|
| name | phone | active |
| Hotel Mayur | 98XXXXXXXX | yes |

- `cuts`: cleaning styles separated by `|`. Leave empty if none.
- `active`: `no` hides a fish or hotel without deleting it.
- Max 10 fish fit on one WhatsApp list; more are paged automatically.

Then **File → Share → Publish to web** → pick the *Fish* tab → *Comma-separated values (.csv)* → **Publish**,
copy the link into `SHEET_FISH_CSV_URL`. Repeat for *Hotels* → `SHEET_HOTELS_CSV_URL`.
Changes show up in the bot within 5 minutes.
⚠️ A published link is readable by anyone who has it (it contains hotel phone numbers). Don't share it.

### 3. Email report (optional – skip for now)
The bot works without email. To add it later: turn on 2-Step Verification, then create an **App Password** at
[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords).
`SMTP_USER` = your Gmail address, `SMTP_PASSWORD` = the 16-letter app password, `OWNER_EMAIL` = where reports go.
Leave these three empty and no email is sent.

### 4. Free database
Create a free Postgres at [neon.tech](https://neon.tech) (region: Singapore/Mumbai). Copy the connection
string into `DATABASE_URL`. (Render's own disk is wiped on every restart, so orders must live here.)

### 5. Free hosting on Render
1. Put this folder in a **private** GitHub repo.
2. [render.com](https://render.com) → **New → Blueprint** → pick the repo (uses `render.yaml`).
3. Fill in the environment variables: `WA_TOKEN`, `WA_APP_SECRET`, `DATABASE_URL`, `OWNER_WHATSAPP`
   (e.g. `918999363856`), `SHEET_FISH_CSV_URL`, `SHEET_HOTELS_CSV_URL`. `WA_VERIFY_TOKEN` and `CRON_SECRET` are generated; open them to copy.
4. After deploy, open `https://<your-app>.onrender.com/` – you should see `{"ok": true, ...}`.

### 6. Connect the webhook
Meta app → **WhatsApp → Configuration → Webhook → Edit**:
- Callback URL: `https://<your-app>.onrender.com/webhook`
- Verify token: the `WA_VERIFY_TOKEN` value from Render
- Then **Manage → subscribe to `messages`**.

### 7. Keep it awake and on time (free cron)
Render's free plan sleeps after 15 minutes idle, which would miss 11:00 PM. At
[cron-job.org](https://cron-job.org) create a job every **5 minutes**:
`https://<your-app>.onrender.com/cron/tick?secret=<CRON_SECRET>`.
This keeps the app awake and runs the reminder (10:30), lock (11:00) and report (11:30). Every step runs only once per day.

### 8. Test
From a verified phone listed in the Hotels tab, send **Hi** to +1 555 630 5723 and place an order.
From the owner phone send **summary**, then **report** to get a draft PDF.

---

## The 24-hour rule (important for the 11:30 PM WhatsApp report)
WhatsApp lets a business send a normal message to a person only if that person messaged the business
in the **last 24 hours**. This matters for the owner, who receives the report:

- **Easiest:** send the bot any message (e.g. `summary`) once every evening, before 11:30 PM.
  The report then always arrives at 11:30 PM.
- **Safety net (built in):** if the report couldn't be delivered, the bot notices (WhatsApp tells it
  the message wasn't delivered) and **resends it automatically the next time you message the bot**,
  e.g. when you say "hi" in the morning.
- **Permanent fix (recommended once live):** create an approved *Utility* template so the report can be
  sent any time: WhatsApp Manager → **Message templates → Create** → Category *Utility*, name
  `daily_order_report`, language English, **Header: Document**, body e.g. "Tonight's consolidated fish
  order report is attached." Once approved, set `WA_REPORT_TEMPLATE=daily_order_report`. (About ₹0.12 per message.)
- Hotels that ordered today are always inside their window, so their confirmations and the "closed"
  notice always work. Reminders to hotels that haven't written in 24h need a template too
  (`order_reminder` → `WA_REMINDER_TEMPLATE`).

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `CUTOFF_TIME` | 23:00 | Orders lock |
| `REPORT_TIME` | 23:30 | Report sent |
| `REMINDER_TIME` | 22:30 | Reminder to hotels without an order |
| `TIMEZONE` | Asia/Kolkata | |
| `MAX_KG_PER_ITEM` | 200 | Rejects typos like 2000 |
| `BUSINESS_NAME` | Fish Supply | Shown in the menu and PDF |

## Run locally
```bash
pip install -r requirements-dev.txt
pytest -q                      # simulates a full day with a fake WhatsApp
uvicorn app.main:app --reload  # without WA_TOKEN, messages are printed instead of sent
```

## Going live later
Move from the test number to your real business number (Meta "coexistence" lets you keep using the
WhatsApp Business app on the same number). Only `WA_PHONE_NUMBER_ID` and `WA_TOKEN` change.
