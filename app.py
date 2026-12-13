import os
from datetime import date, datetime, timedelta

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from apscheduler.schedulers.background import BackgroundScheduler

from config import Config
from db import run_query
from utils.decorators import admin_required, employee_required
from utils.email_utils import send_overdue_notice, send_maintenance_digest

app = Flask(__name__)
app.config.from_object(Config)

TOOL_STATUSES = ("available", "issued", "damaged", "maintenance")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def now():
    return datetime.now().replace(microsecond=0)


def parse_dt(value):
    """Parse the value of an <input type="datetime-local"> field."""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except (ValueError, TypeError):
        return None


def default_return_value():
    return (now() + timedelta(hours=Config.DEFAULT_LOAN_HOURS)).strftime("%Y-%m-%dT%H:%M")


def late_text(expected_return, ref=None):
    """'' if not late, else a short human string like '2d 3h' / '5h 10m' / '12m'."""
    ref = ref or datetime.now()
    if not expected_return or ref <= expected_return:
        return ""
    secs = int((ref - expected_return).total_seconds())
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def current_user():
    if "user_id" not in session:
        return None
    return run_query("SELECT * FROM users WHERE id=%s", (session["user_id"],), fetchone=True)


@app.template_filter("dt")
def fmt_datetime(value):
    return value.strftime("%d %b %Y, %I:%M %p") if value else "—"


@app.template_filter("d")
def fmt_date(value):
    return value.strftime("%d %b %Y") if value else "—"


@app.context_processor
def inject_globals():
    user = current_user()
    pending = 0
    if user and user["role"] == "admin":
        pending = run_query("SELECT COUNT(*) c FROM tool_requests WHERE status='pending'", fetchone=True)["c"]
    return {"current_user": user, "pending_count": pending}


def get_tool(tool_id):
    return run_query("SELECT * FROM tools WHERE id=%s", (tool_id,), fetchone=True)


def user_active_tool_ids(uid):
    """Tools this employee already has requested (pending/approved) or currently holds."""
    rows = run_query(
        """SELECT tool_id FROM tool_requests WHERE user_id=%s AND status IN ('pending','approved')
           UNION
           SELECT tool_id FROM tool_issues WHERE user_id=%s AND status='issued'""",
        (uid, uid), fetchall=True)
    return {r["tool_id"] for r in rows}


def next_qr_code():
    row = run_query("SELECT COALESCE(MAX(id),0)+1 AS n FROM tools", fetchone=True)
    n = int(row["n"])
    while run_query("SELECT id FROM tools WHERE qr_code=%s", (f"TL-{n:04d}",), fetchone=True):
        n += 1
    return f"TL-{n:04d}"


# ------------------------------------------------------------------
# Automated reminders (overdue returns + maintenance due)
# ------------------------------------------------------------------
def run_reminders():
    """
    Sends (1) an overdue-return email to each employee holding a late tool (max once a day each)
    and (2) a maintenance-due digest email to every admin (max once a day per tool).
    Returns a dict with real counts + the error messages, so the UI can tell the truth.
    """
    with app.app_context():
        today = date.today()
        result = {"overdue_matched": 0, "overdue_sent": 0, "maint_matched": 0,
                  "maint_sent": 0, "failed": 0, "errors": []}

        # ---- 1. overdue returns ----
        overdue = run_query(
            """SELECT i.id, i.expected_return, u.full_name, u.email, t.name, t.qr_code
               FROM tool_issues i
               JOIN users u ON u.id = i.user_id
               JOIN tools t ON t.id = i.tool_id
               WHERE i.status='issued' AND i.expected_return < %s
                 AND (i.overdue_notified_on IS NULL OR i.overdue_notified_on < %s)""",
            (now(), today), fetchall=True)
        result["overdue_matched"] = len(overdue)
        for row in overdue:
            ok, err = send_overdue_notice(row["full_name"], row["email"], row["name"], row["qr_code"],
                                          row["expected_return"], late_text(row["expected_return"]))
            if ok:
                run_query("UPDATE tool_issues SET overdue_notified_on=%s WHERE id=%s", (today, row["id"]), commit=True)
                result["overdue_sent"] += 1
            else:
                result["failed"] += 1
                result["errors"].append(err)

        # ---- 2. maintenance due ----
        window = today + timedelta(days=Config.MAINTENANCE_REMINDER_DAYS)
        due_tools = run_query(
            """SELECT * FROM tools
               WHERE next_maintenance_due IS NOT NULL AND next_maintenance_due <= %s
                 AND status IN ('available','issued')
                 AND (maintenance_reminder_on IS NULL OR maintenance_reminder_on < %s)
               ORDER BY next_maintenance_due""",
            (window, today), fetchall=True)
        result["maint_matched"] = len(due_tools)
        if due_tools:
            admins = run_query("SELECT full_name, email FROM users WHERE role='admin'", fetchall=True)
            any_sent = False
            if not admins:
                result["failed"] += 1
                result["errors"].append("No admin accounts found to send the maintenance reminder to.")
            for a in admins:
                ok, err = send_maintenance_digest(a["full_name"], a["email"], due_tools)
                if ok:
                    any_sent = True
                    result["maint_sent"] += 1
                else:
                    result["failed"] += 1
                    result["errors"].append(err)
            if any_sent:
                for t in due_tools:
                    run_query("UPDATE tools SET maintenance_reminder_on=%s WHERE id=%s", (today, t["id"]), commit=True)
        return result


scheduler = BackgroundScheduler()
scheduler.add_job(run_reminders, "cron", hour=Config.REMINDER_HOUR, minute=0, id="daily_reminders")
# avoid starting twice under Flask's debug auto-reloader
if (not Config.DEBUG) or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
    scheduler.start()


# ------------------------------------------------------------------
# Public routes
# ------------------------------------------------------------------
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("admin_dashboard") if session["role"] == "admin" else url_for("employee_dashboard"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    departments = run_query("SELECT * FROM departments ORDER BY name", fetchall=True)
    if request.method == "POST":
        full_name = request.form["full_name"].strip()
        email = request.form["email"].strip().lower()
        username = request.form["username"].strip().lower()
        emp_code = request.form["emp_code"].strip().upper()
        department_id = request.form.get("department_id") or None
        designation = request.form.get("designation", "").strip()
        phone = request.form.get("phone", "").strip()
        password = request.form["password"]

        existing = run_query(
            "SELECT id FROM users WHERE username=%s OR email=%s OR emp_code=%s",
            (username, email, emp_code), fetchone=True)
        if existing:
            flash("Username, email or employee ID is already registered. Please log in.", "danger")
            return redirect(url_for("register"))

        run_query(
            """INSERT INTO users (full_name, email, username, password_hash, role, emp_code, department_id, designation, phone)
               VALUES (%s,%s,%s,%s,'employee',%s,%s,%s,%s)""",
            (full_name, email, username, generate_password_hash(password), emp_code,
             department_id, designation, phone), commit=True)
        flash("Account created! Please log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", departments=departments)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip().lower()
        password = request.form["password"]
        user = run_query("SELECT * FROM users WHERE username=%s", (username,), fetchone=True)
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["role"] = user["role"]
            session["full_name"] = user["full_name"]
            flash(f"Welcome back, {user['full_name']}!", "success")
            return redirect(url_for("admin_dashboard") if user["role"] == "admin" else url_for("employee_dashboard"))
        flash("Invalid username or password.", "danger")
        return redirect(url_for("login"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


# ------------------------------------------------------------------
# Employee routes
# ------------------------------------------------------------------
@app.route("/employee/dashboard")
@employee_required
def employee_dashboard():
    uid = session["user_id"]
    issued = run_query(
        """SELECT i.*, t.name, t.qr_code, t.category FROM tool_issues i
           JOIN tools t ON t.id=i.tool_id WHERE i.user_id=%s AND i.status='issued' ORDER BY i.expected_return""",
        (uid,), fetchall=True)
    for row in issued:
        row["late"] = late_text(row["expected_return"])
    stats = {
        "available": run_query("SELECT COUNT(*) c FROM tools WHERE status='available'", fetchone=True)["c"],
        "my_issued": len(issued),
        "my_requests": run_query(
            "SELECT COUNT(*) c FROM tool_requests WHERE user_id=%s AND status IN ('pending','approved')",
            (uid,), fetchone=True)["c"],
        "my_overdue": sum(1 for r in issued if r["late"]),
    }
    return render_template("employee_dashboard.html", stats=stats, issued=issued)


@app.route("/employee/tools")
@employee_required
def browse_tools():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    status = request.args.get("status", "").strip()

    query = "SELECT * FROM tools WHERE 1=1"
    params = []
    if q:
        query += " AND (name LIKE %s OR brand LIKE %s OR model LIKE %s OR qr_code LIKE %s)"
        params += [f"%{q}%"] * 4
    if category:
        query += " AND category=%s"
        params.append(category)
    if status:
        query += " AND status=%s"
        params.append(status)
    query += " ORDER BY name"

    tools = run_query(query, tuple(params), fetchall=True)
    categories = run_query("SELECT DISTINCT category FROM tools ORDER BY category", fetchall=True)
    return render_template("browse_tools.html", tools=tools, categories=categories, q=q,
                           selected_category=category, selected_status=status,
                           active_ids=user_active_tool_ids(session["user_id"]))


@app.route("/employee/request/<int:tool_id>", methods=["GET", "POST"])
@employee_required
def request_tool(tool_id):
    uid = session["user_id"]
    tool = get_tool(tool_id)
    if not tool:
        flash("Tool not found.", "danger")
        return redirect(url_for("browse_tools"))
    if tool["status"] != "available":
        flash(f"'{tool['name']}' is currently {tool['status']} and can't be requested.", "danger")
        return redirect(url_for("browse_tools"))
    if tool_id in user_active_tool_ids(uid):
        flash("You already have this tool requested or issued.", "warning")
        return redirect(url_for("browse_tools"))

    if request.method == "POST":
        purpose = request.form["purpose"].strip()
        expected_return = parse_dt(request.form.get("expected_return"))
        if not expected_return or expected_return <= now():
            flash("Please choose an expected return date & time in the future.", "danger")
            return redirect(url_for("request_tool", tool_id=tool_id))
        run_query(
            "INSERT INTO tool_requests (user_id, tool_id, purpose, expected_return, status) VALUES (%s,%s,%s,%s,'pending')",
            (uid, tool_id, purpose, expected_return), commit=True)
        flash(f"Request for '{tool['name']}' sent. You'll be able to collect it once the crib approves it.", "success")
        return redirect(url_for("my_tools"))

    return render_template("request_tool.html", tool=tool, default_return=default_return_value())


@app.route("/employee/cancel-request/<int:req_id>", methods=["POST"])
@employee_required
def cancel_request(req_id):
    req = run_query("SELECT * FROM tool_requests WHERE id=%s AND user_id=%s", (req_id, session["user_id"]), fetchone=True)
    if not req or req["status"] not in ("pending", "approved"):
        flash("Request not found or already processed.", "danger")
    else:
        run_query("UPDATE tool_requests SET status='cancelled' WHERE id=%s", (req_id,), commit=True)
        flash("Request cancelled.", "success")
    return redirect(url_for("my_tools"))


@app.route("/employee/my-tools")
@employee_required
def my_tools():
    uid = session["user_id"]
    requests_ = run_query(
        """SELECT r.*, t.name, t.qr_code, t.location FROM tool_requests r
           JOIN tools t ON t.id=r.tool_id
           WHERE r.user_id=%s AND r.status IN ('pending','approved') ORDER BY r.requested_on DESC""",
        (uid,), fetchall=True)
    rejected = run_query(
        """SELECT r.*, t.name FROM tool_requests r JOIN tools t ON t.id=r.tool_id
           WHERE r.user_id=%s AND r.status='rejected' ORDER BY r.decided_on DESC LIMIT 5""",
        (uid,), fetchall=True)
    issued = run_query(
        """SELECT i.*, t.name, t.qr_code FROM tool_issues i JOIN tools t ON t.id=i.tool_id
           WHERE i.user_id=%s AND i.status='issued' ORDER BY i.expected_return""",
        (uid,), fetchall=True)
    for row in issued:
        row["late"] = late_text(row["expected_return"])
    history = run_query(
        """SELECT i.*, t.name FROM tool_issues i JOIN tools t ON t.id=i.tool_id
           WHERE i.user_id=%s AND i.status='returned' ORDER BY i.returned_on DESC LIMIT 20""",
        (uid,), fetchall=True)
    return render_template("my_tools.html", requests_=requests_, rejected=rejected, issued=issued, history=history)


# ------------------------------------------------------------------
# Admin: dashboard
# ------------------------------------------------------------------
@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    counts = {s: 0 for s in TOOL_STATUSES}
    for r in run_query("SELECT status, COUNT(*) c FROM tools GROUP BY status", fetchall=True):
        counts[r["status"]] = r["c"]
    total = sum(counts.values())
    pct = {s: (round(counts[s] * 100 / total, 1) if total else 0) for s in TOOL_STATUSES}

    today = date.today()
    stats = {
        "total": total,
        "counts": counts,
        "pct": pct,
        "overdue": run_query("SELECT COUNT(*) c FROM tool_issues WHERE status='issued' AND expected_return < %s",
                             (now(),), fetchone=True)["c"],
        "pending_requests": run_query("SELECT COUNT(*) c FROM tool_requests WHERE status='pending'", fetchone=True)["c"],
        "open_maintenance": run_query(
            "SELECT COUNT(*) c FROM maintenance_records WHERE status IN ('open','in_progress')", fetchone=True)["c"],
        "employees": run_query("SELECT COUNT(*) c FROM users WHERE role='employee'", fetchone=True)["c"],
    }

    overdue_list = run_query(
        """SELECT i.*, u.full_name, u.emp_code, t.name, t.qr_code FROM tool_issues i
           JOIN users u ON u.id=i.user_id JOIN tools t ON t.id=i.tool_id
           WHERE i.status='issued' AND i.expected_return < %s ORDER BY i.expected_return LIMIT 6""",
        (now(),), fetchall=True)
    for row in overdue_list:
        row["late"] = late_text(row["expected_return"])

    maint_due = run_query(
        """SELECT * FROM tools WHERE next_maintenance_due IS NOT NULL AND next_maintenance_due <= %s
           AND status IN ('available','issued') ORDER BY next_maintenance_due LIMIT 6""",
        (today + timedelta(days=Config.MAINTENANCE_REMINDER_DAYS + 7),), fetchall=True)

    recent = run_query(
        """SELECT i.*, u.full_name, t.name FROM tool_issues i
           JOIN users u ON u.id=i.user_id JOIN tools t ON t.id=i.tool_id ORDER BY i.id DESC LIMIT 8""",
        fetchall=True)
    return render_template("admin_dashboard.html", stats=stats, overdue_list=overdue_list,
                           maint_due=maint_due, recent=recent, today=today)


# ------------------------------------------------------------------
# Admin: tools
# ------------------------------------------------------------------
@app.route("/admin/tools")
@admin_required
def manage_tools():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip()
    query = "SELECT * FROM tools WHERE 1=1"
    params = []
    if q:
        query += " AND (name LIKE %s OR brand LIKE %s OR model LIKE %s OR qr_code LIKE %s OR serial_no LIKE %s)"
        params += [f"%{q}%"] * 5
    if status:
        query += " AND status=%s"
        params.append(status)
    query += " ORDER BY qr_code"
    tools = run_query(query, tuple(params), fetchall=True)
    return render_template("manage_tools.html", tools=tools, q=q, selected_status=status, today=date.today())


@app.route("/admin/tools/add", methods=["GET", "POST"])
@admin_required
def add_tool():
    categories = run_query("SELECT DISTINCT category FROM tools ORDER BY category", fetchall=True)
    if request.method == "POST":
        name = request.form["name"].strip()
        category = request.form.get("category", "").strip() or "General"
        brand = request.form.get("brand", "").strip() or None
        model = request.form.get("model", "").strip() or None
        serial_no = request.form.get("serial_no", "").strip() or None
        location = request.form.get("location", "").strip() or None
        purchase_date = request.form.get("purchase_date") or None
        try:
            interval = max(0, int(request.form.get("maintenance_interval_days") or 0))
        except ValueError:
            interval = 0
        qr_code = request.form.get("qr_code", "").strip().upper()

        if qr_code and run_query("SELECT id FROM tools WHERE qr_code=%s", (qr_code,), fetchone=True):
            flash("A tool with this QR code already exists.", "danger")
            return redirect(url_for("add_tool"))
        if not qr_code:
            qr_code = next_qr_code()

        next_due = (date.today() + timedelta(days=interval)) if interval > 0 else None
        last_done = date.today() if interval > 0 else None
        new_id = run_query(
            """INSERT INTO tools (name, category, brand, model, serial_no, qr_code, location, status, purchase_date,
                                  maintenance_interval_days, last_maintained_on, next_maintenance_due)
               VALUES (%s,%s,%s,%s,%s,%s,%s,'available',%s,%s,%s,%s)""",
            (name, category, brand, model, serial_no, qr_code, location, purchase_date, interval, last_done, next_due),
            commit=True)
        flash(f"'{name}' registered with QR code {qr_code}. Print its label below.", "success")
        return redirect(url_for("tool_detail", tool_id=new_id))
    return render_template("add_tool.html", categories=categories)


@app.route("/admin/tools/<int:tool_id>")
@admin_required
def tool_detail(tool_id):
    tool = get_tool(tool_id)
    if not tool:
        flash("Tool not found.", "danger")
        return redirect(url_for("manage_tools"))
    issues = run_query(
        """SELECT i.*, u.full_name, u.emp_code FROM tool_issues i JOIN users u ON u.id=i.user_id
           WHERE i.tool_id=%s ORDER BY i.id DESC LIMIT 10""", (tool_id,), fetchall=True)
    for row in issues:
        row["late"] = late_text(row["expected_return"]) if row["status"] == "issued" else ""
    records = run_query(
        "SELECT * FROM maintenance_records WHERE tool_id=%s ORDER BY id DESC LIMIT 10", (tool_id,), fetchall=True)
    return render_template("tool_detail.html", tool=tool, issues=issues, records=records, today=date.today())


@app.route("/admin/tools/delete/<int:tool_id>", methods=["POST"])
@admin_required
def delete_tool(tool_id):
    busy = run_query(
        """SELECT (SELECT COUNT(*) FROM tool_issues WHERE tool_id=%s AND status='issued') +
                  (SELECT COUNT(*) FROM tool_requests WHERE tool_id=%s AND status IN ('pending','approved')) AS c""",
        (tool_id, tool_id), fetchone=True)["c"]
    if busy:
        flash("Cannot delete: this tool is issued or has active requests.", "danger")
        return redirect(url_for("tool_detail", tool_id=tool_id))
    run_query("DELETE FROM tools WHERE id=%s", (tool_id,), commit=True)
    flash("Tool removed from the crib.", "success")
    return redirect(url_for("manage_tools"))


# ------------------------------------------------------------------
# Admin: employees & departments
# ------------------------------------------------------------------
@app.route("/admin/employees")
@admin_required
def manage_employees():
    q = request.args.get("q", "").strip()
    dept = request.args.get("department", "").strip()
    query = """
        SELECT u.*, d.name AS department_name,
          (SELECT COUNT(*) FROM tool_issues i WHERE i.user_id=u.id AND i.status='issued') AS tools_issued,
          (SELECT COUNT(*) FROM tool_issues i WHERE i.user_id=u.id AND i.status='issued' AND i.expected_return < %s) AS overdue,
          (SELECT COUNT(*) FROM tool_requests r WHERE r.user_id=u.id AND r.status IN ('pending','approved')) AS open_requests
        FROM users u LEFT JOIN departments d ON d.id=u.department_id
        WHERE u.role='employee'"""
    params = [now()]
    if q:
        query += " AND (u.full_name LIKE %s OR u.email LIKE %s OR u.username LIKE %s OR u.emp_code LIKE %s)"
        params += [f"%{q}%"] * 4
    if dept:
        query += " AND u.department_id=%s"
        params.append(dept)
    query += " ORDER BY u.created_at DESC"
    employees = run_query(query, tuple(params), fetchall=True)
    departments = run_query("SELECT * FROM departments ORDER BY name", fetchall=True)
    return render_template("manage_employees.html", employees=employees, departments=departments,
                           q=q, selected_department=dept)


@app.route("/admin/employees/<int:emp_id>")
@admin_required
def employee_detail(emp_id):
    emp = run_query(
        """SELECT u.*, d.name AS department_name FROM users u LEFT JOIN departments d ON d.id=u.department_id
           WHERE u.id=%s AND u.role='employee'""", (emp_id,), fetchone=True)
    if not emp:
        flash("Employee not found.", "danger")
        return redirect(url_for("manage_employees"))
    issued = run_query(
        """SELECT i.*, t.name, t.qr_code FROM tool_issues i JOIN tools t ON t.id=i.tool_id
           WHERE i.user_id=%s AND i.status='issued' ORDER BY i.expected_return""", (emp_id,), fetchall=True)
    for row in issued:
        row["late"] = late_text(row["expected_return"])
    requests_ = run_query(
        """SELECT r.*, t.name FROM tool_requests r JOIN tools t ON t.id=r.tool_id
           WHERE r.user_id=%s AND r.status IN ('pending','approved') ORDER BY r.requested_on DESC""",
        (emp_id,), fetchall=True)
    history = run_query(
        """SELECT i.*, t.name FROM tool_issues i JOIN tools t ON t.id=i.tool_id
           WHERE i.user_id=%s AND i.status='returned' ORDER BY i.returned_on DESC LIMIT 20""",
        (emp_id,), fetchall=True)
    return render_template("employee_detail.html", emp=emp, issued=issued, requests_=requests_, history=history)


@app.route("/admin/departments", methods=["GET", "POST"])
@admin_required
def departments():
    if request.method == "POST":
        name = request.form["name"].strip()
        if not name:
            flash("Department name is required.", "danger")
        elif run_query("SELECT id FROM departments WHERE name=%s", (name,), fetchone=True):
            flash("That department already exists.", "warning")
        else:
            run_query("INSERT INTO departments (name) VALUES (%s)", (name,), commit=True)
            flash(f"Department '{name}' added.", "success")
        return redirect(url_for("departments"))
    rows = run_query(
        """SELECT d.*, (SELECT COUNT(*) FROM users u WHERE u.department_id=d.id AND u.role='employee') AS emp_count
           FROM departments d ORDER BY d.name""", fetchall=True)
    return render_template("departments.html", departments=rows)


# ------------------------------------------------------------------
# Admin: requests (approve / reject)
# ------------------------------------------------------------------
@app.route("/admin/requests")
@admin_required
def admin_requests():
    base = """SELECT r.*, u.full_name, u.emp_code, d.name AS department_name, t.name AS tool_name,
                     t.qr_code, t.status AS tool_status
              FROM tool_requests r
              JOIN users u ON u.id=r.user_id
              LEFT JOIN departments d ON d.id=u.department_id
              JOIN tools t ON t.id=r.tool_id """
    pending = run_query(base + "WHERE r.status='pending' ORDER BY r.requested_on", fetchall=True)
    approved = run_query(base + "WHERE r.status='approved' ORDER BY r.decided_on", fetchall=True)
    recent = run_query(base + "WHERE r.status IN ('rejected','cancelled','issued') ORDER BY r.id DESC LIMIT 10",
                       fetchall=True)
    return render_template("admin_requests.html", pending=pending, approved=approved, recent=recent)


@app.route("/admin/requests/<int:req_id>/approve", methods=["POST"])
@admin_required
def approve_request(req_id):
    req = run_query("SELECT * FROM tool_requests WHERE id=%s", (req_id,), fetchone=True)
    if not req or req["status"] != "pending":
        flash("Request not found or already processed.", "danger")
        return redirect(url_for("admin_requests"))
    tool = get_tool(req["tool_id"])
    if tool["status"] != "available":
        flash(f"Can't approve — '{tool['name']}' is currently {tool['status']}.", "danger")
        return redirect(url_for("admin_requests"))
    clash = run_query("SELECT id FROM tool_requests WHERE tool_id=%s AND status='approved'", (tool["id"],), fetchone=True)
    if clash:
        flash("Another employee's request for this tool is already approved and awaiting pickup.", "warning")
        return redirect(url_for("admin_requests"))
    remarks = request.form.get("remarks", "").strip() or None
    run_query("UPDATE tool_requests SET status='approved', decided_on=%s, admin_remarks=%s WHERE id=%s",
              (now(), remarks, req_id), commit=True)
    flash("Request approved. The employee can now collect the tool — scan its QR code at the crib to issue it.", "success")
    return redirect(url_for("admin_requests"))


@app.route("/admin/requests/<int:req_id>/reject", methods=["POST"])
@admin_required
def reject_request(req_id):
    req = run_query("SELECT * FROM tool_requests WHERE id=%s", (req_id,), fetchone=True)
    if not req or req["status"] not in ("pending", "approved"):
        flash("Request not found or already processed.", "danger")
        return redirect(url_for("admin_requests"))
    remarks = request.form.get("remarks", "").strip() or "Rejected by tool crib."
    run_query("UPDATE tool_requests SET status='rejected', decided_on=%s, admin_remarks=%s WHERE id=%s",
              (now(), remarks, req_id), commit=True)
    flash("Request rejected.", "success")
    return redirect(url_for("admin_requests"))


# ------------------------------------------------------------------
# Admin: QR scan -> issue / return
# ------------------------------------------------------------------
@app.route("/admin/scan")
@admin_required
def scan_tool():
    code = request.args.get("code", "").strip().upper()
    tool = approved = current_issue = employees = None
    if code:
        tool = run_query("SELECT * FROM tools WHERE qr_code=%s", (code,), fetchone=True)
        if not tool:
            flash(f"No tool found with QR code '{code}'.", "danger")
        else:
            approved = run_query(
                """SELECT r.*, u.full_name, u.emp_code FROM tool_requests r JOIN users u ON u.id=r.user_id
                   WHERE r.tool_id=%s AND r.status='approved' ORDER BY r.decided_on""",
                (tool["id"],), fetchall=True)
            current_issue = run_query(
                """SELECT i.*, u.full_name, u.emp_code, u.phone FROM tool_issues i JOIN users u ON u.id=i.user_id
                   WHERE i.tool_id=%s AND i.status='issued'""", (tool["id"],), fetchone=True)
            if current_issue:
                current_issue["late"] = late_text(current_issue["expected_return"])
            if tool["status"] == "available":
                employees = run_query(
                    "SELECT id, full_name, emp_code FROM users WHERE role='employee' ORDER BY full_name", fetchall=True)
    return render_template("scan_tool.html", code=code, tool=tool, approved=approved or [],
                           current_issue=current_issue, employees=employees or [],
                           default_return=default_return_value())


@app.route("/admin/issue-request/<int:req_id>", methods=["POST"])
@admin_required
def issue_approved(req_id):
    req = run_query("SELECT * FROM tool_requests WHERE id=%s", (req_id,), fetchone=True)
    if not req or req["status"] != "approved":
        flash("Request not found or not approved.", "danger")
        return redirect(url_for("admin_requests"))
    tool = get_tool(req["tool_id"])
    if tool["status"] != "available":
        flash(f"Can't issue — tool is currently {tool['status']}.", "danger")
        return redirect(url_for("scan_tool", code=tool["qr_code"]))
    run_query(
        """INSERT INTO tool_issues (tool_id, user_id, request_id, issued_on, expected_return, status)
           VALUES (%s,%s,%s,%s,%s,'issued')""",
        (tool["id"], req["user_id"], req_id, now(), req["expected_return"]), commit=True)
    run_query("UPDATE tool_requests SET status='issued' WHERE id=%s", (req_id,), commit=True)
    run_query("UPDATE tools SET status='issued' WHERE id=%s", (tool["id"],), commit=True)
    flash(f"'{tool['name']}' issued. Expected back by {req['expected_return'].strftime('%d %b, %I:%M %p')}.", "success")
    return redirect(url_for("scan_tool", code=tool["qr_code"]))


@app.route("/admin/direct-issue/<int:tool_id>", methods=["POST"])
@admin_required
def direct_issue(tool_id):
    tool = get_tool(tool_id)
    if not tool or tool["status"] != "available":
        flash("This tool isn't available to issue.", "danger")
        return redirect(url_for("scan_tool", code=tool["qr_code"] if tool else ""))
    emp_id = request.form.get("employee_id")
    emp = run_query("SELECT * FROM users WHERE id=%s AND role='employee'", (emp_id,), fetchone=True)
    expected_return = parse_dt(request.form.get("expected_return"))
    if not emp or not expected_return or expected_return <= now():
        flash("Choose an employee and a future expected-return time.", "danger")
        return redirect(url_for("scan_tool", code=tool["qr_code"]))
    held = run_query("SELECT r.id, u.full_name FROM tool_requests r JOIN users u ON u.id=r.user_id "
                     "WHERE r.tool_id=%s AND r.status='approved'", (tool_id,), fetchone=True)
    if held:
        flash(f"This tool is reserved for {held['full_name']} (approved request). Issue it from their request instead.", "warning")
        return redirect(url_for("scan_tool", code=tool["qr_code"]))
    run_query(
        """INSERT INTO tool_issues (tool_id, user_id, request_id, issued_on, expected_return, status)
           VALUES (%s,%s,NULL,%s,%s,'issued')""", (tool_id, emp["id"], now(), expected_return), commit=True)
    run_query("UPDATE tools SET status='issued' WHERE id=%s", (tool_id,), commit=True)
    flash(f"'{tool['name']}' issued directly to {emp['full_name']}.", "success")
    return redirect(url_for("scan_tool", code=tool["qr_code"]))


@app.route("/admin/return/<int:issue_id>", methods=["POST"])
@admin_required
def return_tool(issue_id):
    issue = run_query("SELECT * FROM tool_issues WHERE id=%s", (issue_id,), fetchone=True)
    if not issue or issue["status"] != "issued":
        flash("Issue record not found or already returned.", "danger")
        return redirect(url_for("admin_dashboard"))
    condition = request.form.get("condition", "good")
    if condition not in ("good", "damaged", "needs_maintenance"):
        condition = "good"
    notes = request.form.get("notes", "").strip() or None
    tool = get_tool(issue["tool_id"])
    returned_on = now()
    late = late_text(issue["expected_return"], returned_on)

    run_query("""UPDATE tool_issues SET status='returned', returned_on=%s, return_condition=%s, return_notes=%s
                 WHERE id=%s""", (returned_on, condition, notes, issue_id), commit=True)

    if condition == "good":
        run_query("UPDATE tools SET status='available' WHERE id=%s", (tool["id"],), commit=True)
        msg = f"'{tool['name']}' returned in good condition and is available again."
    else:
        new_status = "damaged" if condition == "damaged" else "maintenance"
        rec_type = "damage" if condition == "damaged" else "repair"
        description = notes or ("Reported damaged on return." if condition == "damaged"
                                else "Flagged for maintenance on return.")
        run_query("UPDATE tools SET status=%s WHERE id=%s", (new_status, tool["id"]), commit=True)
        run_query("""INSERT INTO maintenance_records (tool_id, record_type, description, reported_by, status)
                     VALUES (%s,%s,%s,%s,'open')""", (tool["id"], rec_type, description, session["user_id"]), commit=True)
        msg = f"'{tool['name']}' returned as {condition.replace('_', ' ')} — logged in Maintenance and removed from circulation."

    if late:
        msg += f" ⏱ Returned {late} late."
    flash(msg, "success" if condition == "good" and not late else "warning")
    return redirect(url_for("scan_tool", code=tool["qr_code"]))


@app.route("/admin/issued")
@admin_required
def issued_tools():
    rows = run_query(
        """SELECT i.*, u.full_name, u.emp_code, d.name AS department_name, t.name, t.qr_code
           FROM tool_issues i JOIN users u ON u.id=i.user_id
           LEFT JOIN departments d ON d.id=u.department_id JOIN tools t ON t.id=i.tool_id
           WHERE i.status='issued' ORDER BY i.expected_return""", fetchall=True)
    overdue_count = 0
    for row in rows:
        row["late"] = late_text(row["expected_return"])
        if row["late"]:
            overdue_count += 1
    return render_template("issued_tools.html", rows=rows, overdue_count=overdue_count)


# ------------------------------------------------------------------
# Admin: maintenance
# ------------------------------------------------------------------
@app.route("/admin/maintenance")
@admin_required
def maintenance():
    today = date.today()
    active = run_query(
        """SELECT m.*, t.name, t.qr_code, t.status AS tool_status FROM maintenance_records m
           JOIN tools t ON t.id=m.tool_id WHERE m.status IN ('open','in_progress') ORDER BY m.id DESC""",
        fetchall=True)
    done = run_query(
        """SELECT m.*, t.name, t.qr_code FROM maintenance_records m JOIN tools t ON t.id=m.tool_id
           WHERE m.status='completed' ORDER BY m.id DESC LIMIT 15""", fetchall=True)
    due_soon = run_query(
        """SELECT * FROM tools WHERE next_maintenance_due IS NOT NULL AND next_maintenance_due <= %s
           AND status IN ('available','issued') ORDER BY next_maintenance_due""",
        (today + timedelta(days=14),), fetchall=True)
    form_tools = run_query("SELECT id, name, qr_code, status FROM tools WHERE status != 'issued' ORDER BY name",
                           fetchall=True)
    return render_template("maintenance.html", active=active, done=done, due_soon=due_soon,
                           form_tools=form_tools, today=today)


@app.route("/admin/maintenance/add", methods=["POST"])
@admin_required
def add_maintenance():
    tool = get_tool(request.form.get("tool_id"))
    if not tool:
        flash("Select a valid tool.", "danger")
        return redirect(url_for("maintenance"))
    if tool["status"] == "issued":
        flash("That tool is currently issued — get it returned first.", "danger")
        return redirect(url_for("maintenance"))
    rec_type = request.form.get("record_type", "preventive")
    if rec_type not in ("damage", "preventive", "repair"):
        rec_type = "preventive"
    description = request.form.get("description", "").strip() or "Scheduled maintenance"
    due = request.form.get("due_date") or None
    run_query("""INSERT INTO maintenance_records (tool_id, record_type, description, reported_by, due_date, status)
                 VALUES (%s,%s,%s,%s,%s,'open')""",
              (tool["id"], rec_type, description, session["user_id"], due), commit=True)
    if tool["status"] == "available":
        run_query("UPDATE tools SET status='maintenance' WHERE id=%s", (tool["id"],), commit=True)
        run_query("""UPDATE tool_requests SET status='cancelled', admin_remarks='Tool sent for maintenance'
                     WHERE tool_id=%s AND status='approved'""", (tool["id"],), commit=True)
    flash(f"Maintenance record created for '{tool['name']}'.", "success")
    return redirect(url_for("maintenance"))


@app.route("/admin/maintenance/<int:rec_id>/start", methods=["POST"])
@admin_required
def start_maintenance(rec_id):
    rec = run_query("SELECT * FROM maintenance_records WHERE id=%s", (rec_id,), fetchone=True)
    if not rec or rec["status"] != "open":
        flash("Record not found or already started.", "danger")
        return redirect(url_for("maintenance"))
    run_query("UPDATE maintenance_records SET status='in_progress' WHERE id=%s", (rec_id,), commit=True)
    run_query("UPDATE tools SET status='maintenance' WHERE id=%s AND status!='issued'", (rec["tool_id"],), commit=True)
    flash("Maintenance started — tool is now marked 'maintenance'.", "success")
    return redirect(url_for("maintenance"))


@app.route("/admin/maintenance/<int:rec_id>/complete", methods=["POST"])
@admin_required
def complete_maintenance(rec_id):
    rec = run_query("SELECT * FROM maintenance_records WHERE id=%s", (rec_id,), fetchone=True)
    if not rec or rec["status"] == "completed":
        flash("Record not found or already completed.", "danger")
        return redirect(url_for("maintenance"))
    try:
        cost = float(request.form.get("cost")) if request.form.get("cost") else None
    except ValueError:
        cost = None
    today = date.today()
    run_query("UPDATE maintenance_records SET status='completed', completed_on=%s, cost=%s WHERE id=%s",
              (today, cost, rec_id), commit=True)
    remaining = run_query(
        "SELECT COUNT(*) c FROM maintenance_records WHERE tool_id=%s AND status IN ('open','in_progress')",
        (rec["tool_id"],), fetchone=True)["c"]
    tool = get_tool(rec["tool_id"])
    if remaining == 0 and tool["status"] in ("damaged", "maintenance"):
        interval = tool["maintenance_interval_days"] or 0
        next_due = (today + timedelta(days=interval)) if interval > 0 else None
        run_query("""UPDATE tools SET status='available', last_maintained_on=%s, next_maintenance_due=%s,
                     maintenance_reminder_on=NULL WHERE id=%s""", (today, next_due, tool["id"]), commit=True)
        flash(f"Maintenance completed — '{tool['name']}' is back in the crib and available.", "success")
    else:
        flash("Maintenance record completed (tool still has other open records).", "success")
    return redirect(url_for("maintenance"))


# ------------------------------------------------------------------
# Admin: manual reminder trigger (same job the scheduler runs daily)
# ------------------------------------------------------------------
@app.route("/admin/run-reminders", methods=["POST"])
@admin_required
def trigger_reminders():
    r = run_reminders()
    matched = r["overdue_matched"] + r["maint_matched"]
    sent = r["overdue_sent"] + r["maint_sent"]
    detail = f"(overdue returns: {r['overdue_sent']}/{r['overdue_matched']} sent · maintenance due: {r['maint_matched']} tool(s), {r['maint_sent']} admin email(s) sent)"
    if matched == 0:
        flash("Nothing to remind right now — no overdue returns and no maintenance due soon (or reminders were already sent today).", "success")
    elif r["failed"] == 0:
        flash(f"✅ Reminder emails sent successfully {detail}.", "success")
    else:
        reason = r["errors"][0] if r["errors"] else "unknown error"
        level = "warning" if sent > 0 else "danger"
        icon = "⚠️" if sent > 0 else "❌"
        flash(f"{icon} {r['failed']} email(s) failed {detail}. Reason: {reason}", level)
    return redirect(url_for("admin_dashboard"))


# ------------------------------------------------------------------
if __name__ == "__main__":
    app.run(debug=Config.DEBUG)
