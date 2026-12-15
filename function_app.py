from connector import app as application, refresh_orders_from_odoo
import azure.functions as func
import logging
from pathlib import Path
import mimetypes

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

DOC_DIR = Path(__file__).resolve().parent / "doc"


@app.route(
    route="doc/{*path}",
    methods=["GET"],
    auth_level=func.AuthLevel.ANONYMOUS,
)
def serve_docs(req: func.HttpRequest) -> func.HttpResponse:
    path = req.route_params.get("path") or "index.html"
    file_path = (DOC_DIR / path).resolve()

    if not file_path.is_relative_to(DOC_DIR.resolve()):
        return func.HttpResponse("Forbidden", status_code=403)

    if not file_path.is_file():
        return func.HttpResponse("Not found", status_code=404)

    mime_type = (
        mimetypes.guess_type(str(file_path))[0]
        or "application/octet-stream"
    )

    return func.HttpResponse(
        body=file_path.read_bytes(),
        mimetype=mime_type,
        status_code=200,
    )