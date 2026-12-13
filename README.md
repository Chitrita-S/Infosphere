# 🛠️ ToolCrib — Manufacturing Tool Crib Management System

A web app that replaces manual registers in a factory tool crib. Tools carry **QR labels**; employees **request**
tools online; the crib **approves**, then **issues / receives** them by scanning the QR code. Overdue returns and
maintenance schedules are tracked, with **automatic email reminders**.

**Stack:** Python (Flask) · HTML/CSS/JS (Jinja2) · MySQL

## ✨ Features
| Area | What it does |
|---|---|
| Tool registration | Name, category, brand, model, serial no, rack location, maintenance interval, auto-generated unique QR code + printable label |
| Employees & departments | Employee sign-up with Employee ID, department, designation; admin can view every employee's activity and add departments |
| Request & approval | Employee requests a tool with purpose + expected return time → admin approves / rejects (with remarks) |
| QR tracking | Admin scans the QR (camera / USB scanner / typing) → **issue** an approved request, **direct-issue** to a walk-up employee, or **accept a return** |
| Return management | Expected vs actual return, overdue flags with "late by" time, return condition (good / needs maintenance / damaged) |
| Maintenance tracking | Damaged / flagged tools auto-create a maintenance job and leave circulation; preventive schedules per tool; start → complete workflow with cost; completed tools return to stock and the next due date is rescheduled |
| Email notifications | Overdue-return email to the employee and a maintenance-due digest to admins — sent automatically every day at `REMINDER_HOUR`, or on demand with a dashboard button. Failures show the real reason. |
| Dashboard | Available / Issued / Damaged / In-maintenance counts, utilization bar, overdue list, maintenance due list, pending requests, recent activity |

## 🚀 Setup
1. Unzip and open a terminal in the folder.
2. Run `setup.bat` (Windows) or `chmod +x setup.sh && ./setup.sh` (Mac/Linux) → creates `venv/`, installs packages, creates `.env`.
3. Edit `.env` → set `DB_PASSWORD` (MySQL) and the `MAIL_*` values (see below).
4. Create the database: `mysql -u root -p < schema.sql` (creates `toolcrib_system` + 10 sample tools + 6 departments).
5. Create the admin login: `python create_admin.py` (defaults: `admin` / `admin123`).
6. Run: `python app.py` → open http://127.0.0.1:5000

Employees sign up themselves (Employee Sign Up). Log in as admin for the crib side.

## 🔄 Typical flow
1. Employee logs in → **Browse Tools** → **Request** (purpose + expected return time).
2. Admin → **Requests** → **Approve**.
3. Employee comes to the crib. Admin → **Scan QR** → scans the tool's label → **Issue Tool**.
4. On return, admin scans again → picks the **condition** → **Accept Return**.
   *Damaged / needs-maintenance* tools are logged in **Maintenance** automatically.
5. Admin → **Maintenance** → Start Work → Complete → the tool is available again.

## 📱 QR codes
Open **Tools → View / QR** to see a tool's QR label and click **Print QR Label**. The QR simply encodes the tool's
code (e.g. `TL-0001`). The scan page also accepts a USB scanner (types into the box) or manual typing.
The QR image and the camera scanner use small JS libraries loaded from a CDN, so the browser needs internet for those two features.
Camera access works on `http://localhost` or HTTPS.

## 📧 Email setup (important)
Gmail needs an **App Password**: Google Account → Security → 2-Step Verification ON → App Passwords → create one.
Put it in `.env`:
```
MAIL_USERNAME=youremail@gmail.com
MAIL_PASSWORD=<16-character app password, no spaces>
```
Then use **Dashboard → Send Email Reminders Now** to test. The message tells you how many emails were really sent,
or the exact error if they failed. The employee's / admin's email addresses come from their accounts.

## ⚙️ Settings (`.env`)
`DEFAULT_LOAN_HOURS` (default return time suggestion) · `MAINTENANCE_REMINDER_DAYS` (email this many days before a
maintenance due date) · `REMINDER_HOUR` (daily auto-reminder time, 24h).

## 📁 Structure
```
app.py  config.py  db.py  create_admin.py  schema.sql  requirements.txt  setup.sh/.bat  .env.example
utils/   decorators.py  email_utils.py
templates/  (all HTML pages)      static/css/style.css  static/js/script.js
```
