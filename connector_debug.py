import os
import time
import requests
import uuid
import copy
from azure.identity import DefaultAzureCredential, ClientSecretCredential
from azure.cosmos import CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from flask import Flask, request, jsonify
from werkzeug.exceptions import HTTPException
from datetime import datetime

from odooapi import (
    create_order,
    get_order,
    odoo_validate_token,
    list_orders,
    list_pending_orders,
    list_completed_orders,
    mark_complete,
)

GRAPH_URL = "https://graph.microsoft.com"
GRAPH = f"{GRAPH_URL}/beta"

RETRY_THRESHOLD = 5
database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
credential_container_name = "NITROKEY_TOKEN"


fidoFields = ["FidoRequest", "FidoResponse"]
cosmos_endpt = os.environ.get("COSMOS_ENDPOINT")
credential = DefaultAzureCredential()
cosmos_client = CosmosClient(cosmos_endpt, credential=credential)

database = cosmos_client.get_database_client(database_name)
orders_container = database.get_container_client(orders_container_name)
credential_container = database.get_container_client(credential_container_name)

cached_token = None

if os.environ.get("CROSS_TENANT", "False").strip().lower() == "true":
    entra_credential = ClientSecretCredential(
        tenant_id=os.environ["ENTRA_TENANT_ID"],
        client_id=os.environ["CLIENT_ID"],
        client_secret=os.environ["CLIENT_SECRET"]
    )
else:
    entra_credential = credential


app = Flask(__name__)

@app.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, HTTPException):
        return e
    return jsonify({"reason": str(e)}), 503


@app.route("/alive")
def alive():
    return jsonify({"status": "running", "v": 1})

def refresh_orders_from_odoo():
    print("OK")