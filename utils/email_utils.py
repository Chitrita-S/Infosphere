import smtplib
import ssl
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from config import Config


def _is_configured():
    placeholders = {"youremail@gmail.com", "your_app_password", ""}
    return (Config.MAIL_USERNAME not in placeholders) and (Config.MAIL_PASSWORD not in placeholders)


def send_email(to_email, subject, html_body):
    """
    Sends an email using the SMTP settings in .env.
    Returns (ok: bool, error_message: str | None) so callers can show the REAL reason on failure.
    """
    if not _is_configured():
        err = "MAIL_USERNAME / MAIL_PASSWORD are missing or still placeholder values in your .env file."
        print(f"[EMAIL NOT SENT] To: {to_email} | {err}")
        return False, err

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{Config.MAIL_SENDER_NAME} <{Config.MAIL_USERNAME}>"
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html"))

    try:
        context = ssl.create_default_context()
        if Config.MAIL_PORT == 465:
            server = smtplib.SMTP_SSL(Config.MAIL_SERVER, Config.MAIL_PORT, context=context, timeout=20)
        else:
            server = smtplib.SMTP(Config.MAIL_SERVER, Config.MAIL_PORT, timeout=20)
            server.starttls(context=context)
        with server:
            server.login(Config.MAIL_USERNAME, Config.MAIL_PASSWORD)
            server.sendmail(Config.MAIL_USERNAME, to_email, msg.as_string())
        print(f"[EMAIL SENT] To: {to_email} | Subject: {subject}")
        return True, None
    except smtplib.SMTPAuthenticationError:
        err = ("The mail server rejected the login. For Gmail, use a 16-character App Password "
               "(not your normal password) in MAIL_PASSWORD.")
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    print(f"[EMAIL FAILED] To: {to_email} | {err}")
    return False, err


def send_overdue_notice(emp_name, emp_email, tool_name, qr_code, expected_return, late_text):
    subject = f"OVERDUE: '{tool_name}' was due back {expected_return.strftime('%d %b, %I:%M %p')}"
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:500px;margin:auto;">
      <h2 style="color:#c2410c;">Tool Return Overdue</h2>
      <p>Hi {emp_name},</p>
      <p>The following tool issued to you has not been returned to the tool crib:</p>
      <p style="font-size:16px;font-weight:bold;">{tool_name} <span style="color:#6b7280;">({qr_code})</span></p>
      <p>Expected return: <b>{expected_return.strftime('%d %b %Y, %I:%M %p')}</b><br>
         Overdue by: <b>{late_text}</b></p>
      <p>Please return it to the tool crib as soon as possible so others can use it.</p>
      <p style="margin-top:24px;">Thanks,<br>{Config.MAIL_SENDER_NAME}</p>
    </div>"""
    return send_email(emp_email, subject, html)


def send_maintenance_digest(admin_name, admin_email, tools):
    """tools: list of dicts with name, qr_code, next_maintenance_due, status"""
    rows = "".join(
        f"<tr><td style='padding:6px 10px;border-bottom:1px solid #eee;'>{t['name']}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee;'>{t['qr_code']}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee;'>{t['next_maintenance_due'].strftime('%d %b %Y')}</td>"
        f"<td style='padding:6px 10px;border-bottom:1px solid #eee;'>{t['status']}</td></tr>"
        for t in tools
    )
    subject = f"Maintenance due: {len(tools)} tool(s) need servicing soon"
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;">
      <h2 style="color:#c2410c;">Maintenance Due Reminder</h2>
      <p>Hi {admin_name},</p>
      <p>These tools are due (or overdue) for scheduled maintenance:</p>
      <table style="border-collapse:collapse;width:100%;font-size:14px;">
        <tr style="background:#f3f4f6;text-align:left;">
          <th style="padding:6px 10px;">Tool</th><th style="padding:6px 10px;">QR Code</th>
          <th style="padding:6px 10px;">Due Date</th><th style="padding:6px 10px;">Current Status</th></tr>
        {rows}
      </table>
      <p style="margin-top:20px;">Open the Maintenance page to send them for servicing.</p>
      <p>Thanks,<br>{Config.MAIL_SENDER_NAME}</p>
    </div>"""
    return send_email(admin_email, subject, html)
