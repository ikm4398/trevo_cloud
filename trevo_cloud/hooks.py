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

scheduler_events = {
    "daily": [
        f"{app_name}.utils.licence_check.check_expiring_licences"
    ]
}