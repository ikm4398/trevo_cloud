import frappe
from frappe.utils import get_url
from html import escape
import traceback

SUPPORT_EMAIL = "support@trevocloud.com"
SUPPORT_PHONE = "+1-800-123-4567"
HELP_DESK_URL = "https://support.trevocloud.com"
USER_MANUAL_URL = "https://trevocloud.com/docs/user-manual"
PRODUCT_DOCS_URL = "https://trevocloud.com/docs"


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


def is_newly_active(doc, method=None):
    status = getattr(doc, "custom_licence_status", None)
    if status != "Active":
        return False

    if method == "after_insert" or getattr(doc, "flags", None) and getattr(doc.flags, "in_insert", False):
        return True

    previous_status = None
    if getattr(doc, "_doc_before_save", None):
        previous_status = getattr(doc._doc_before_save, "custom_licence_status", None)

    if previous_status is None:
        previous_status = doc.get_db_value("custom_licence_status")

    return previous_status != "Active"


def format_email_content(customer_name, subscribed_modules, licence_doc, doc):
    product_name = "Trevo Cloud ERP"
    login_url = get_url()

    modules_html = "<li>None selected</li>"
    if subscribed_modules:
        modules_html = "".join(f"<li>{escape(module)}</li>" for module in subscribed_modules)

    start_date = get_project_agreement_start_date(doc) or get_project_last_billing_date(doc)
    end_date = get_project_agreement_end_date(doc)
    billing_frequency = getattr(doc, "custom_billing_frequency", "")

    return f"""
    <div style="font-family: Arial, sans-serif; color: #333;">
        <h2>Welcome to {product_name}</h2>

        <p>Hi <strong>{escape(customer_name)}</strong>,</p>

        <p>Your license is now active and your Trevo Cloud ERP account is ready.</p>

        <h3>Subscription Details</h3>
        <ul>
            <li><strong>Subscribed Modules:</strong>
                <ul>{modules_html}</ul>
            </li>
            <li><strong>License Key:</strong> {escape(getattr(licence_doc, 'license_key', 'N/A'))}</li>
            <li><strong>Subscription Start Date:</strong> {escape(str(start_date) if start_date else 'N/A')}</li>
            <li><strong>Subscription End Date:</strong> {escape(str(end_date) if end_date else 'N/A')}</li>
            <li><strong>Billing Frequency:</strong> {escape(billing_frequency or 'N/A')}</li>
        </ul>

        <p>
            <a href="{login_url}" style="display:inline-block;padding:10px 20px;background:#0d6efd;color:#fff;text-decoration:none;border-radius:4px;">Login to Trevo Cloud</a>
        </p>

        <h3>Helpful Links</h3>
        <ul>
            <li><a href="{USER_MANUAL_URL}">User Manual</a></li>
            <li><a href="{PRODUCT_DOCS_URL}">Product Documentation</a></li>
            <li><a href="{HELP_DESK_URL}">Help Desk</a></li>
        </ul>

        <h3>Support</h3>
        <p>If you need assistance, contact us at <a href="mailto:{SUPPORT_EMAIL}">{SUPPORT_EMAIL}</a> or call {SUPPORT_PHONE}.</p>

        <hr>
        <p>Thank you for choosing {product_name}.</p>
    </div>
    """


def create_notification_log(doc, subject, message, status, details=None, recipients=None):
    def _build_log(log_type):
        log = frappe.new_doc("Notification Log")
        log.subject = subject
        log.type = log_type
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

    try:
        return _build_log("Alert")
    except Exception:
        frappe.log_error(frappe.get_traceback(), title="Onboarding Email Notification Log failed")
        return None


def send_onboarding_email_on_activation(doc, method=None):
    logger = frappe.logger("onboarding_email")

    try:
        logger.info("=" * 60)
        logger.info(f"HOOK TRIGGERED: {method}")
        logger.info(f"PROJECT: {doc.name}")
        logger.info(f"IS NEW: {doc.is_new()}")

        logger.info(f"Licence Enable: {getattr(doc, 'custom_licence_enable', None)}")
        logger.info(f"Licence Status: {getattr(doc, 'custom_licence_status', None)}")
        logger.info(f"Email Sent Flag: {getattr(doc, 'custom_onboarding_email_sent', None)}")
        logger.info(f"Customer Email: {getattr(doc, 'custom_email', None)}")

        if not parse_bool(getattr(doc, "custom_licence_enable", 0)):
            logger.warning("STOP: Licence not enabled")
            return

        if not is_newly_active(doc, method):
            logger.info("STOP: Licence is not newly activated")
            return

        if parse_bool(getattr(doc, "custom_onboarding_email_sent", 0)):
            logger.warning("STOP: Email already sent")
            return

        customer_email = get_customer_email(doc)
        if not customer_email:
            logger.error("STOP: No customer email")
            create_notification_log(
                doc,
                f"Onboarding Email Failed - {doc.name}",
                "Customer email was not available for onboarding email delivery.",
                "Failed",
            )
            return

        licence_name = getattr(doc, "custom_licence", None)
        if not licence_name:
            logger.error("STOP: No licence linked")
            create_notification_log(
                doc,
                f"Onboarding Email Failed - {doc.name}",
                "No licence record is linked to the project.",
                "Failed",
            )
            return

        licence_doc = frappe.get_doc("ERP Licence", licence_name)
        logger.info(f"Licence Loaded: {licence_doc.name}")

        if not getattr(licence_doc, "license_key", None):
            logger.error("STOP: Licence key missing")
            create_notification_log(
                doc,
                f"Onboarding Email Failed - {doc.name}",
                "Licence key is missing on the linked ERP Licence.",
                "Failed",
            )
            return

        customer_name = get_customer_name(doc)
        subscribed_modules = get_subscribed_modules(doc)
        subject = f"Welcome to Trevo Cloud ERP - {customer_name}"
        message = format_email_content(customer_name, subscribed_modules, licence_doc, doc)

        logger.info(f"Sending onboarding email to {customer_email}")

        send_status = "Sent"
        send_error = None

        try:
            frappe.sendmail(
                recipients=[customer_email],
                subject=subject,
                message=message,
                now=True,
                delayed=False,
                retry=3,
            )
            logger.info("EMAIL SENT SUCCESSFULLY")
        except Exception as email_exception:
            send_status = "Failed"
            send_error = traceback.format_exc()
            logger.error("ERROR SENDING ONBOARDING EMAIL")
            logger.error(str(email_exception))
            logger.error(send_error)

        log_name = create_notification_log(
            doc,
            f"Onboarding Email - {doc.name}",
            message,
            send_status,
            details=send_error,
            recipients=[customer_email],
        )

        if send_status == "Sent":
            if getattr(doc, "meta", None) and doc.meta.has_field("custom_onboarding_email_sent"):
                frappe.db.set_value(
                    "Project",
                    doc.name,
                    "custom_onboarding_email_sent",
                    1,
                )
                frappe.db.commit()
                logger.info("FLAG SET: custom_onboarding_email_sent = 1")
            else:
                logger.warning("custom_onboarding_email_sent field is not defined for Project; email will not be marked as sent")

            logger.info(f"Notification Log created: {log_name}")
        else:
            logger.warning(f"Onboarding email failed, Notification Log created: {log_name}")

    except Exception as e:
        logger.error("ERROR OCCURRED")
        logger.error(str(e))
        logger.error(traceback.format_exc())
