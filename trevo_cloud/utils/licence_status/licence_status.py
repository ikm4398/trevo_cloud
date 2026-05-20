# trevo_cloud/utils/licence_status/licence_status.py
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
DEACTIVATED_STATUS = "Deactivated"


def validate_licence(doc, method=None):
    update_licence_status(doc)


def update_licence_status(doc, method=None):
    status = compute_project_licence_status(doc)
    if status and doc.get("custom_licence_status") != status:
        doc.custom_licence_status = status


def compute_project_licence_status(doc):
    if not parse_bool(doc.custom_licence_enable):
        return DRAFT_STATUS

    last_billing_date = doc.custom_last_billing_date
    billing_frequency = doc.custom_billing_frequency

    if not last_billing_date or not billing_frequency:
        return DRAFT_STATUS

    try:
        last_billing = get_datetime(last_billing_date)
    except Exception:
        return DRAFT_STATUS

    months = FREQUENCY_TO_MONTHS.get(billing_frequency)
    if not months:
        return DRAFT_STATUS

    next_due = add_months(last_billing, months)
    now = now_datetime()
    notify_days = parse_int(doc.custom_notify_before_expiry_days, default=DEFAULT_NOTIFY_BEFORE_DAYS)
    grace_enabled = parse_bool(doc.custom_grace_period_enable)

    if grace_enabled and has_grace_configuration(doc):
        ensure_grace_period_dates(doc, next_due)

    if now > next_due:
        if grace_enabled:
            grace_status = evaluate_grace_period(doc, now, next_due)
            if grace_status:
                return grace_status
        return DEACTIVATED_STATUS

    days_until_due = date_diff(next_due, now)
    if days_until_due <= notify_days:
        return EXPIRING_SOON_STATUS

    return ACTIVE_STATUS


def get_erp_licence_status(doc):
    if not parse_bool(doc.custom_licence_enable):
        return "Deactivated"

    if doc.custom_licence_status in {ACTIVE_STATUS, EXPIRING_SOON_STATUS, GRACE_PERIOD_STATUS}:
        return "Active"

    return "Deactivated"


def build_licence_values(doc):
    return {
        "project": doc.name,
        "start_date": doc.custom_agreement_start_date or doc.custom_last_billing_date,
        "end_date": doc.custom_agreement_end_date or doc.custom_last_billing_date,
        "status": get_erp_licence_status(doc),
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
        digits = re.findall(r"\d+", value)
        if digits:
            return int(digits[0])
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

    if not doc.custom_grace_period_start_date:
        doc.custom_grace_period_start_date = next_due

    if not doc.custom_grace_period_end_date:
        doc.custom_grace_period_end_date = add_days(doc.custom_grace_period_start_date, grace_days)


def evaluate_grace_period(doc, now, next_due):
    grace_days = parse_int(doc.custom_grace_period_days)
    start_date = doc.custom_grace_period_start_date or next_due
    end_date = doc.custom_grace_period_end_date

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
        return DEACTIVATED_STATUS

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
                    last_billing = get_datetime(doc.custom_last_billing_date)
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
