# trevo_cloud/api/verify_licence/verify_licence.py
import frappe
from frappe.utils import now_datetime, get_datetime
from trevo_cloud.utils.licence_status.licence_status import compute_project_licence_status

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

    now = now_datetime()
    status = licence.status
    if licence.project:
        try:
            project = frappe.get_doc("Project", licence.project)
            computed_status = compute_project_licence_status(project)
            if computed_status:
                status = computed_status
                if status != licence.status:
                    frappe.db.set_value("ERP Licence", licence.name, "status", status)
        except Exception:
            status = licence.status

    if not status:
        result["message"] = "Licence status is undefined."
        return result
    try:
        end = get_datetime(licence.end_date)
    except Exception:
        result["message"] = "Licence end date is invalid."
        return result

    days_remaining = max(0, (end - now).days)

    expiring_soon = status == "Expiring Soon"
    days_str = "day" if days_remaining == 1 else "days"

    if status == "Draft":
        result["message"] = "Licence is not yet active."
    elif status in {"Suspended", "Deactivated"}:
        result["message"] = "Licence has been suspended. Please contact Customer support to renew."
    elif status == "Cancelled":
        result["message"] = "Licence has been permanently cancelled and cannot be reactivated."
    elif status == "Grace Period":
        result.update({
            "valid": True,
            "status": status,
            "days_remaining": days_remaining,
            "expiring_soon": False,
            "message": f"Licence is in grace period and remains active until {end.date()}. Please renew to restore full access.",
        })
    elif status in {"Active", "Expiring Soon"}:
        result.update({
            "valid": True,
            "status": status,
            "days_remaining": days_remaining,
            "expiring_soon": expiring_soon,
            "message": (
                f"Licence expires in {days_remaining} {days_str}. Please renew."
                if expiring_soon
                else f"Licence valid. {days_remaining} {days_str} remaining."
            ),
        })
    else:
        result["message"] = "Licence status is invalid. Please contact Customer support."

    if result["valid"]:
        frappe.db.set_value("ERP Licence", licence.name, {
            "last_verified_at": now,
            "server_fingerprint": server_fingerprint or licence.server_fingerprint,
        })

    return result