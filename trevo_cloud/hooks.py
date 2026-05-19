app_name = "trevo_cloud"
app_title = "Trevo Cloud"
app_publisher = "w"
app_description = "w"
app_email = "wad@md.d"
app_license = "mit"

# Apps
# ------------------
override_whitelisted_methods = {
    f"{app_name}.api.verify_licence.verify_licence": f"{app_name}.api.verify_licence.verify_licence"
}

# scheduler_events = {
#     "daily": [
#         f"{app_name}.utils.licence_check.check_expiring_licences"
#     ]
# }

# Fixtures for client Scripts
# for exporting client scripts, run in terminal: bench export-fixtures
fixtures = [
    {
        "dt": "Client Script",
        "filters": [
            ["dt", "in", ["Project",]]
        ]
    }
]

doc_events = {
    "Project": {
        "validate": f"{app_name}.utils.licence_status.licence_status.validate_licence",
        "before_save": [
            f"{app_name}.utils.licence_status.licence_status.update_licence_status",
            f"{app_name}.utils.licence_status.licence_status.sync_project_licence",
        ],
        "after_insert": f"{app_name}.utils.send_email.send_onboarding_email.send_onboarding_email_on_activation",
        "on_update": f"{app_name}.utils.send_email.send_onboarding_email.send_onboarding_email_on_activation"
    }
}

scheduler_events = {
    "daily": [
        f"{app_name}.utils.licence_status.licence_status.check_all_licences"
    ]
}