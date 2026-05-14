import frappe
from frappe.utils import now_datetime, add_days

def check_expiring_licences():
    licences = frappe.get_all(
        "ERP Licence",
        filters={"status": "Active"},
        fields=["name", "end_date", "project"],
    )
    for lic in licences:
        project = frappe.get_cached_doc("Project", lic.project)
        notify_days = project.custom_notify_before_expiry_days or 7
        
        days_left = (lic.end_date - now_datetime()).days
        
        if days_left <= 0 and project.custom_auto_suspend_on_expiry:
            frappe.db.set_value("ERP Licence", lic.name, "status", "Deactivated")
            _send_expiry_email(lic, project, expired=True)
        
        elif 0 < days_left <= notify_days:
            _send_expiry_email(lic, project, days_left=days_left)

def _send_expiry_email(lic, project, expired=False, days_left=0):
    email = project.custom_renewal_reminder_email
    if not email:
        return
    subject = "ERP Licence Expired" if expired else f"ERP Licence Expiring in {days_left} days"
    frappe.sendmail(
        recipients=[email],
        subject=subject,
        message=f"Project: {project.project_name}<br>Licence: {lic.name}<br>"
                + ("Your licence has expired and has been suspended." if expired
                   else f"Your licence expires in {days_left} days. Please renew."),
    )