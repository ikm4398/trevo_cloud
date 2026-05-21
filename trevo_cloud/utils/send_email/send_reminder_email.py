# trevo_cloud/utils/send_email/send_reminder_email.py
import frappe
from frappe.utils import add_days, add_months, date_diff, get_datetime, get_url, now_datetime
from html import escape
import traceback

FREQUENCY_TO_MONTHS = {
    "Monthly": 1,
    "Quarterly": 3,
    "Semi-annually": 6,
    "Annually": 12,
}

TRIGGER_REMINDERS = {
    7: ("Renewal Reminder 1", "Your licence is due to expire in 7 days."),
    3: ("Renewal Reminder 2", "Your licence is due to expire in 3 days."),
    1: ("Final Reminder", "Your licence is due to expire tomorrow."),
    0: ("Expiry Notice", "Your licence expires today."),
}
GRACE_REMINDER_NAME = "Grace Period Reminder"
SUSPENSION_NOTICE_NAME = "Suspension Notice"
DATE_FORMAT = "%Y-%m-%d"

ACTIVE_STATUSES = {"Active", "Expiring Soon", "Grace Period"}


def parse_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, int):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "checked"}
    return False


def parse_int(value, default=0):
    try:
        if value is None:
            return default
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            return int(value)
        return int(value)
    except Exception:
        return default


def get_customer_email(doc):
    email = getattr(doc, "custom_email", None)
    if email:
        return email

    customer = getattr(doc, "customer", None)
    if not customer:
        return None

    email = frappe.get_cached_value("Customer", customer, "email_id")
    if email:
        return email

    return frappe.db.get_value(
        "Contact",
        {"customer": customer, "is_primary_contact": 1},
        "email_id",
    )


def get_customer_name(doc):
    customer_name = getattr(doc, "customer_name", None) or getattr(doc, "customer", None)
    if customer_name:
        return customer_name
    if getattr(doc, "project_name", None):
        return doc.project_name
    return "Customer"


def get_subscribed_modules(doc):
    modules = []
    for row in getattr(doc, "custom_subscribed_modules", []) or []:
        if isinstance(row, dict):
            module_name = row.get("module")
        else:
            module_name = getattr(row, "module", None)

        if module_name:
            modules.append(module_name)

    return modules


def _get_child_table_value(doc, table_field, row_field):
    rows = getattr(doc, table_field, []) or []
    if not rows:
        return None

    try:
        rows = sorted(
            rows,
            key=lambda row: int(row.get("idx") if isinstance(row, dict) else getattr(row, "idx", 0))
        )
    except Exception:
        pass

    for row in reversed(rows):
        if isinstance(row, dict):
            value = row.get(row_field)
        else:
            value = getattr(row, row_field, None)
        if value:
            return value
    return None


def get_project_last_billing_date(doc):
    return _get_child_table_value(doc, "custom_billing_date", "last_billing_date") or getattr(doc, "custom_last_billing_date", None)


def get_project_agreement_start_date(doc):
    return _get_child_table_value(doc, "custom_agreement_date", "agreement_start_date") or getattr(doc, "custom_agreement_start_date", None)


def get_project_agreement_end_date(doc):
    return _get_child_table_value(doc, "custom_agreement_date", "agreement_end_date") or getattr(doc, "custom_agreement_end_date", None)


def get_agreement_end_date(doc):
    explicit_end = get_project_agreement_end_date(doc)
    if not explicit_end:
        return None

    try:
        return get_datetime(explicit_end)
    except Exception:
        return None


def get_billing_due_date(doc):
    last_billing = get_project_last_billing_date(doc)
    billing_frequency = getattr(doc, "custom_billing_frequency", None)
    if not last_billing or not billing_frequency:
        return None

    months = FREQUENCY_TO_MONTHS.get(billing_frequency)
    if not months:
        return None

    try:
        return add_months(get_datetime(last_billing), months)
    except Exception:
        return None


def get_expiry_date(doc):
    return get_agreement_end_date(doc)


def get_renewal_link(doc):
    if getattr(doc, "custom_licence", None):
        return f"{get_url()}/app/erp-licence/{doc.custom_licence}"
    return f"{get_url()}/app/project/{doc.name}"


def has_notification_log(doc, subject):
    return frappe.db.exists(
        "Notification Log",
        {
            "document_type": "Project",
            "document_name": doc.name,
            "subject": subject,
        },
    )


def create_notification_log(doc, subject, message, status, details=None, recipients=None):
    try:
        log = frappe.new_doc("Notification Log")
        log.subject = subject
        log.type = "Alert"
        log.email_content = message
        log.document_type = "Project"
        log.document_name = doc.name
        log.email_header = status
        if recipients:
            log.link = ", ".join(recipients)
        if details:
            log.attachment_link = f"<pre>{escape(details)}</pre>"
        log.insert(ignore_permissions=True)
        frappe.db.commit()
        return log.name
    except Exception:
        frappe.log_error(frappe.get_traceback(), title="Renewal Reminder Notification Log failed")
        return None


def format_email_content(doc, customer_name, subscribed_modules, expiry_date, renewal_url, trigger_name, body_text):
    modules_html = "<li>None selected</li>"
    if subscribed_modules:
        modules_html = "".join(f"<li>{escape(module)}</li>" for module in subscribed_modules)

    start_date = get_project_agreement_start_date(doc) or get_project_last_billing_date(doc)
    start_text = escape(start_date.strftime(DATE_FORMAT)) if start_date else "N/A"
    expiry_text = escape(expiry_date.strftime(DATE_FORMAT)) if expiry_date else "N/A"
    billing_frequency = escape(getattr(doc, "custom_billing_frequency", "") or "N/A")
    project_name = escape(getattr(doc, "project_name", doc.name))

    return f"""
    <div style="font-family: Arial, sans-serif; color: #333;">
        <h2>{escape(trigger_name)}</h2>
        <p>Hi <strong>{escape(customer_name)}</strong>,</p>
        <p>{escape(body_text)}</p>
        <h3>Subscription Details</h3>
        <ul>
            <li><strong>Project:</strong> {project_name}</li>
            <li><strong>Subscription Start:</strong> {start_text}</li>
            <li><strong>Expiry Date:</strong> {expiry_text}</li>
            <li><strong>Billing Frequency:</strong> {billing_frequency}</li>
            <li><strong>Subscribed Modules:</strong>
                <ul>{modules_html}</ul>
            </li>
        </ul>
        <p>
            <a href="{renewal_url}" style="display:inline-block;padding:10px 20px;background:#0d6efd;color:#fff;text-decoration:none;border-radius:4px;">Open Renewal Page</a>
        </p>
        <p>You can also manage your license from the Trevo Cloud portal.</p>
        <hr>
        <p>Thank you,<br>The Trevo Cloud Team</p>
    </div>
    """


def send_email(doc, subject, message, recipients):
    if not recipients:
        return False, "No recipients available"

    try:
        frappe.sendmail(
            recipients=recipients,
            subject=subject,
            message=message,
            now=True,
            delayed=False,
            retry=3,
        )
        return True, None
    except Exception:
        return False, traceback.format_exc()


def send_reminder(doc, trigger_name, body_text, expiry_date, recipients, date_marker):
    subject = f"{trigger_name} - {doc.name} - {date_marker.strftime(DATE_FORMAT)} - Expiry {expiry_date.strftime(DATE_FORMAT)}"
    if has_notification_log(doc, subject):
        return

    customer_name = get_customer_name(doc)
    subscribed_modules = get_subscribed_modules(doc)
    renewal_url = get_renewal_link(doc)
    message = format_email_content(doc, customer_name, subscribed_modules, expiry_date, renewal_url, trigger_name, body_text)

    sent, error = send_email(doc, subject, message, recipients)
    log_status = "Sent" if sent else "Failed"
    create_notification_log(
        doc,
        subject,
        message,
        log_status,
        details=error,
        recipients=recipients,
    )


def is_in_grace_period(doc, now, expiry_date):
    if not parse_bool(getattr(doc, "custom_grace_period_enable", 0)):
        return False

    grace_days = parse_int(getattr(doc, "custom_grace_period_days", None))
    start_date = getattr(doc, "custom_grace_period_start_date", None) or expiry_date
    end_date = getattr(doc, "custom_grace_period_end_date", None)
    if not end_date and grace_days > 0:
        end_date = add_days(start_date, grace_days)

    if not start_date or not end_date:
        return False

    try:
        start = get_datetime(start_date)
        end = get_datetime(end_date)
    except Exception:
        return False

    return start <= now <= end


def send_daily_renewal_reminder(doc, previous_status, current_status):
    if not parse_bool(getattr(doc, "custom_renewal_reminder_email", 0)):
        return

    agreement_end_date = get_agreement_end_date(doc)
    billing_due_date = get_billing_due_date(doc)
    if not agreement_end_date and not billing_due_date:
        return

    now = now_datetime()
    recipient = get_customer_email(doc)
    recipients = [recipient] if recipient else []
    expiry_date = agreement_end_date or billing_due_date

    if current_status in {"Suspended", "Deactivated"} and previous_status in ACTIVE_STATUSES:
        send_reminder(
            doc,
            SUSPENSION_NOTICE_NAME,
            "Your Trevo Cloud licence has been suspended as of today.",
            expiry_date,
            recipients,
            now.date(),
        )

    if agreement_end_date:
        days_until_expiry = date_diff(agreement_end_date, now)
        if days_until_expiry in TRIGGER_REMINDERS:
            trigger_name, body_text = TRIGGER_REMINDERS[days_until_expiry]
            send_reminder(doc, trigger_name, body_text, agreement_end_date, recipients, now.date())

        if days_until_expiry < 0 and is_in_grace_period(doc, now, agreement_end_date):
            send_reminder(
                doc,
                GRACE_REMINDER_NAME,
                "Your licence is currently in the grace period. Please renew as soon as possible to restore full service.",
                agreement_end_date,
                recipients,
                now.date(),
            )

    if billing_due_date and billing_due_date != agreement_end_date:
        days_until_due = date_diff(billing_due_date, now)
        if days_until_due in TRIGGER_REMINDERS:
            trigger_name, body_text = TRIGGER_REMINDERS[days_until_due]
            send_reminder(doc, trigger_name, body_text, billing_due_date, recipients, now.date())

        if days_until_due < 0 and is_in_grace_period(doc, now, billing_due_date):
            send_reminder(
                doc,
                GRACE_REMINDER_NAME,
                "Your licence is currently in the grace period. Please renew as soon as possible to restore full service.",
                billing_due_date,
                recipients,
                now.date(),
            )
