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
    validate_token,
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



def validate_login_token(token):
    try:
        validate_token(token)
        return True
    except Exception:
        return False


def get_login_token():
    global cached_token
    if cached_token:
        return cached_token
    try:
        token = credential_container.read_item(
            item="NITROKEY_TOKEN", partition_key="CREDENTIAL"
        ).get("value", None)
    except CosmosResourceNotFoundError:
        token = None
    if token:
        if not validate_login_token(token):
            token = None
    cached_token = token
    return token


def _internal_graph_call(path, method, json_body, retry=0):
    if retry > RETRY_THRESHOLD:
        raise RuntimeError("Too many retries")
    token = entra_credential.get_token(f"{GRAPH_URL}/.default").token
    headers = {"Authorization": f"Bearer {token}"}
    if json_body:
        r = requests.request(
            method, f"{GRAPH}{path}", headers=headers, json=json_body, timeout=30
        )
    else:
        r = requests.request(method, f"{GRAPH}{path}", headers=headers, timeout=30)
    if r.status_code == 429:
        retry_delay = int(r.headers.get("Retry-After", 10))
        time.sleep(retry_delay)
        return _internal_graph_call(path, method, json_body, retry=retry + 1)
    if not r.ok:
        raise RuntimeError(
            f"Graph {r.status_code}: {r.text} (request-id={r.headers.get('request-id', '')})"
        )
    return r.json()


def graph_call(path, method="GET", json_body={}):
    value = []
    while path:
        data = _internal_graph_call(path, method, json_body)
        if "value" not in data:  # Not using pagination
            return data
        value.extend(data.get("value", []))
        next_link = data.get("@odata.nextLink")
        path = next_link.removeprefix(GRAPH) if next_link else None
    return value


@app.route("/alive")
def alive():
    return jsonify({"status": "running"})

def refresh_orders_from_odoo():
    print("OK")