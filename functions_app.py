from connector import app as application
import azure.functions as func
app = func.WsgiFunctionApp(app=application.wsgi_app, http_auth_level=func.AuthLevel.ANONYMOUS)