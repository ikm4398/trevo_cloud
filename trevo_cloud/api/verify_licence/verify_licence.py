# trevo_cloud/api/verify_licence/verify_licence.py
import frappe
from frappe.utils import now_datetime, get_datetime, add_days
import json

@frappe.whitelist(allow_guest=True)
def verify_licence(license_key, server_fingerprint=None):
    """
    Public API — called by client sites.
    Returns licence status without exposing internals.
    """
    result = {
        "valid": False,
        "status": "Invalid",
        "message": "",
        "days_remaining": 0,
        "expiring_soon": False,
    }

    licence = frappe.db.get_value(
        "ERP Licence",
        {"license_key": license_key},
        ["name", "status", "end_date", "project", "server_fingerprint"],
        as_dict=True,
    )

    if not licence:
        result["message"] = "Licence not found."
        return result

    if licence.status == "Deactivated":
        result["message"] = "Licence has been expired. Please contact Customer support."
        return result

    now = now_datetime()
    try:
        end = get_datetime(licence.end_date)
    except Exception:
        result["message"] = "Licence end date is invalid."
        return result

    if now > end:
        result["status"] = "Expired"
        result["message"] = "Licence has expired."
        # Auto-suspend if project setting enabled
        project = frappe.get_doc("Project", licence.project)
        if project.custom_auto_suspend_on_expiry:
            frappe.db.set_value("ERP Licence", licence.name, "status", "Deactivated")
        return result

    days_remaining = (end - now).days
    notify_days = frappe.db.get_value(
        "Project", licence.project, "custom_notify_before_expiry_days"
    ) or 7

    # Update verification timestamp & fingerprint
    frappe.db.set_value("ERP Licence", licence.name, {
        "last_verified_at": now,
        "server_fingerprint": server_fingerprint or licence.server_fingerprint,
    })

    expiring_soon = days_remaining <= int(notify_days)
    days_str = "day" if days_remaining == 1 else "days"

    result.update({
        "valid": True,
        "status": "Active",
        "days_remaining": days_remaining,
        "expiring_soon": expiring_soon,
        "message": f"Licence valid. {days_remaining} {days_str} remaining."
            if not expiring_soon
            else f"Licence expires in {days_remaining} {days_str}. Please renew.",
    })
    return result