# trevo_cloud/utils/licence_status/licence_status.py
import datetime
import re
import uuid

import frappe
from frappe.utils import add_days, add_months, date_diff, get_datetime, now_datetime

from trevo_cloud.utils.send_email.send_reminder_email import send_daily_renewal_reminder

FREQUENCY_TO_MONTHS = {
    "Monthly": 1,
    "Quarterly": 3,
    "Semi-annually": 6,
    "Annually": 12,
}

DEFAULT_NOTIFY_BEFORE_DAYS = 30

DRAFT_STATUS = "Draft"
ACTIVE_STATUS = "Active"
EXPIRING_SOON_STATUS = "Expiring Soon"
GRACE_PERIOD_STATUS = "Grace Period"
SUSPENDED_STATUS = "Suspended"
CANCELLED_STATUS = "Cancelled"
LEGACY_DEACTIVATED_STATUS = "Deactivated"


def validate_licence(doc, method=None):
    update_licence_status(doc)


def update_licence_status(doc, method=None):
    status = compute_project_licence_status(doc)
    if status and doc.get("custom_licence_status") != status:
        doc.custom_licence_status = status


def _normalize_to_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, datetime.date):
        return datetime.datetime(value.year, value.month, value.day)

    try:
        parsed = get_datetime(value)
        if isinstance(parsed, datetime.datetime):
            return parsed
        if isinstance(parsed, datetime.date):
            return datetime.datetime(parsed.year, parsed.month, parsed.day)
    except Exception:
        return None

    return None


def compute_project_licence_status(doc):
    if not parse_bool(doc.custom_licence_enable):
        return DRAFT_STATUS

    current_status = normalize_status(getattr(doc, "custom_licence_status", None))
    if current_status == CANCELLED_STATUS:
        return CANCELLED_STATUS

    agreement_end_date = _normalize_to_datetime(get_project_agreement_end_date(doc))
    billing_due_date = _normalize_to_datetime(get_project_billing_due_date(doc))

    if agreement_end_date and billing_due_date:
        expiry_date = agreement_end_date if agreement_end_date <= billing_due_date else billing_due_date
    else:
        expiry_date = agreement_end_date or billing_due_date

    if not expiry_date:
        return DRAFT_STATUS

    now = now_datetime()
    today = now.date()
    expiry_date = _normalize_to_datetime(expiry_date)
    expiry_day = expiry_date.date()
    notify_days = parse_int(doc.custom_notify_before_expiry_days, default=DEFAULT_NOTIFY_BEFORE_DAYS)
    grace_enabled = parse_bool(doc.custom_grace_period_enable)

    if grace_enabled and has_grace_configuration(doc):
        ensure_grace_period_dates(doc, expiry_date)

    if today > expiry_day:
        if grace_enabled:
            grace_status = evaluate_grace_period(doc, now, expiry_date)
            if grace_status:
                return grace_status
        return SUSPENDED_STATUS

    days_until_due = (expiry_day - today).days
    if days_until_due <= notify_days:
        return EXPIRING_SOON_STATUS

    return ACTIVE_STATUS


def get_erp_licence_status(doc):
    if not parse_bool(doc.custom_licence_enable):
        return DRAFT_STATUS

    project_status = normalize_status(getattr(doc, "custom_licence_status", None))
    if project_status in {ACTIVE_STATUS, EXPIRING_SOON_STATUS, GRACE_PERIOD_STATUS, SUSPENDED_STATUS, CANCELLED_STATUS}:
        return project_status

    return compute_project_licence_status(doc)


def normalize_status(status):
    if status == LEGACY_DEACTIVATED_STATUS:
        return SUSPENDED_STATUS
    return status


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


def get_project_billing_due_date(doc):
    last_billing = get_project_last_billing_date(doc)
    billing_frequency = doc.custom_billing_frequency
    if not last_billing or not billing_frequency:
        return None

    months = FREQUENCY_TO_MONTHS.get(billing_frequency)
    if not months:
        return None

    try:
        due_date = add_months(get_datetime(last_billing), months)
        return _normalize_to_datetime(due_date)
    except Exception:
        return None


def build_licence_values(doc):
    status = normalize_status(getattr(doc, "custom_licence_status", None))
    if not status:
        status = compute_project_licence_status(doc)

    return {
        "project": doc.name,
        "start_date": get_project_agreement_start_date(doc) or get_project_last_billing_date(doc),
        "end_date": get_project_agreement_end_date(doc) or get_project_last_billing_date(doc),
        "status": status,
    }


@frappe.whitelist()
def create_or_update_project_licence(project_name):
    project = frappe.get_doc("Project", project_name)
    licence_name = project.custom_licence

    if not licence_name:
        licence_name = frappe.db.get_value("ERP Licence", {"project": project_name}, "name")

    licence_doc = None
    if licence_name:
        try:
            licence_doc = frappe.get_doc("ERP Licence", licence_name)
        except Exception:
            licence_doc = None

    if not licence_doc:
        licence_doc = frappe.new_doc("ERP Licence")
        licence_doc.license_key = str(uuid.uuid4()).upper()

    licence_doc.update(build_licence_values(project))

    if licence_doc.is_new():
        licence_doc.insert(ignore_permissions=True)
    else:
        licence_doc.save(ignore_permissions=True)

    if project.custom_licence != licence_doc.name:
        frappe.db.set_value("Project", project_name, "custom_licence", licence_doc.name)

    return {
        "name": licence_doc.name,
        "license_key": licence_doc.license_key,
    }


@frappe.whitelist()
def compute_grace_dates(agreement_end_date=None, last_billing_date=None, billing_frequency=None, grace_days=None):
    """Compute grace period start and end dates for the given licence values."""
    agreement_dt = _normalize_to_datetime(agreement_end_date) if agreement_end_date else None
    billing_dt = None

    if last_billing_date and billing_frequency:
        months = FREQUENCY_TO_MONTHS.get(billing_frequency)
        if months:
            try:
                billing_dt = _normalize_to_datetime(add_months(get_datetime(last_billing_date), months))
            except Exception:
                billing_dt = None

    if agreement_dt and billing_dt:
        expiry = agreement_dt if agreement_dt <= billing_dt else billing_dt
    else:
        expiry = agreement_dt or billing_dt

    if not expiry:
        return None

    days = parse_int(grace_days)
    if days <= 0:
        return None

    start = add_days(expiry, 1)
    end = add_days(start, days - 1)

    return {
        "start_date": str(start),
        "end_date": str(end),
    }


def sync_project_licence(doc, method=None):
    if not doc.custom_licence:
        licence_name = frappe.db.get_value("ERP Licence", {"project": doc.name}, "name")
        if not licence_name:
            return
        doc.custom_licence = licence_name

    licence_values = build_licence_values(doc)
    if not licence_values["start_date"] and not licence_values["end_date"]:
        return

    try:
        licence_doc = frappe.get_doc("ERP Licence", doc.custom_licence)
        licence_doc.update(licence_values)
        if not licence_doc.license_key:
            licence_doc.license_key = str(uuid.uuid4()).upper()
        licence_doc.save(ignore_permissions=True)
    except Exception:
        frappe.log_error(frappe.get_traceback(), title=f"Failed syncing ERP Licence for Project {doc.name}")


def parse_int(value, default=0):
    if value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = int(text)
            return parsed
        except Exception:
            if "-" in text:
                return default
            digits = re.findall(r"\d+", text)
            if digits:
                return int(digits[0])
            return default
    try:
        return int(value)
    except Exception:
        return default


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


def has_grace_configuration(doc):
    return bool(
        parse_bool(doc.custom_grace_period_enable)
        and (doc.custom_grace_period_days or doc.custom_grace_period_start_date or doc.custom_grace_period_end_date)
    )


def ensure_grace_period_dates(doc, next_due):
    grace_days = parse_int(doc.custom_grace_period_days)
    if grace_days <= 0:
        return

    computed_start = add_days(next_due, 1)
    computed_end = add_days(computed_start, grace_days - 1)

    doc.custom_grace_period_start_date = computed_start
    doc.custom_grace_period_end_date = computed_end


def evaluate_grace_period(doc, now, next_due):
    grace_days = parse_int(doc.custom_grace_period_days)
    if grace_days <= 0:
        return None

    start_date = doc.custom_grace_period_start_date or add_days(next_due, 1)
    end_date = doc.custom_grace_period_end_date or add_days(start_date, grace_days - 1)

    if not end_date and grace_days > 0:
        end_date = add_days(start_date, grace_days)

    if not end_date:
        return None

    try:
        start = get_datetime(start_date)
        end = get_datetime(end_date)
    except Exception:
        return None

    if start <= now <= end:
        return GRACE_PERIOD_STATUS

    if now > end:
        return SUSPENDED_STATUS

    return None


def check_all_licences():
    projects = frappe.get_all("Project", fields=["name"])

    for project in projects:
        try:
            doc = frappe.get_doc("Project", project.name)
            previous_status = doc.custom_licence_status
            status = compute_project_licence_status(doc)

            if status and doc.custom_licence_status != status:
                doc.custom_licence_status = status
                frappe.db.set_value("Project", project.name, "custom_licence_status", status)

            if parse_bool(doc.custom_licence_enable) and parse_bool(doc.custom_renewal_reminder_email):
                send_daily_renewal_reminder(doc, previous_status, status)

            if has_grace_configuration(doc) and not doc.custom_grace_period_start_date:
                try:
                    last_billing = get_datetime(get_project_last_billing_date(doc))
                    months = FREQUENCY_TO_MONTHS.get(doc.custom_billing_frequency)
                    if months:
                        next_due = add_months(last_billing, months)
                        ensure_grace_period_dates(doc, next_due)
                        frappe.db.set_value(
                            "Project",
                            project.name,
                            {
                                "custom_grace_period_start_date": doc.custom_grace_period_start_date,
                                "custom_grace_period_end_date": doc.custom_grace_period_end_date,
                            },
                        )
                except Exception:
                    pass
        except Exception:
            frappe.log_error(frappe.get_traceback(), title=f"Licence status scheduler failed for Project {project.name}")
