app_name = "pos_auto_close"
app_title = "POS Auto Close"
app_publisher = "Gift Mugweni"
app_description = "Automatically close open POS sessions at a daily cut-off time per POS Profile"
app_email = "giftmugweni@gmail.com"
app_license = "mit"

required_apps = ["erpnext"]

# The scheduler ticks roughly every 5 minutes, so a session closes within a few
# minutes after its cut-off, not on the exact second.
scheduler_events = {
	"cron": {
		"*/5 * * * *": ["pos_auto_close.tasks.close_due_sessions"],
	},
}
