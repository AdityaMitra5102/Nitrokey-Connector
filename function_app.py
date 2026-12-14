from connector_debug import app as application, refresh_orders_from_odoo
import azure.functions as func
import logging
app = func.WsgiFunctionApp(app=application.wsgi_app, http_auth_level=func.AuthLevel.FUNCTION)


@app.timer_trigger(
    schedule="0 0 2 * * *",      # 02:00 every day (NCRONTAB, 6 fields)
    arg_name="timer",
    run_on_startup=False,
    use_monitor=False,
)
def nightly_job(timer: func.TimerRequest):
    if timer.past_due:
        logging.warning("Nightly refresh job is running late")
    try:
        refresh_orders_from_odoo()
        logging.info("Refresh ran successfully")
    except Exception as e:
        logging.error(f"Refresh failed {e}")