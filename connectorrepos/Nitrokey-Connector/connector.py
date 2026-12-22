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
)

GRAPH_URL = "https://graph.microsoft.com"
GRAPH = f"{GRAPH_URL}/beta"

RETRY_THRESHOLD = 5
database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
completed_orders_container_name = "COMPLETED_ORDERS"
credential_container_name = "NITROKEY_TOKEN"

cached_token = None
fidoFields = ["FidoRequest", "FidoResponse"]
credential = DefaultAzureCredential()
entra_credential = credential


cosmos_endpt = os.environ.get("COSMOS_ENDPOINT")
cosmos_client = CosmosClient(cosmos_endpt, credential=credential)
database = cosmos_client.get_database_client(database_name)
orders_container = database.get_container_client(orders_container_name)
completed_orders_container = database.get_container_client(
    completed_orders_container_name
)
credential_container = database.get_container_client(credential_container_name)


if os.environ.get("CROSS_TENANT", "False").strip().lower() == "true":
    entra_credential = ClientSecretCredential(
        tenant_id=os.environ.get("ENTRA_TENANT_ID"),
        client_id=os.environ.get("ENTRA_CLIENT_ID"),
        client_secret=os.environ.get("ENTRA_CLIENT_SECRET"),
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
        ct = validate_token(token)
        return ct
    except Exception:
        return False


def get_login_token():
    global cached_token
    if cached_token:
        return cached_token
    try:
        token = credential_container.read_item(
            item="NITROKEY_TOKEN", partition_key="CREDENTIAL"
        ).get("value")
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


@app.route("/login", methods=["POST"])
def login_token():
    global cached_token
    token = request.form.get("token", "")
    cached_token = None
    token = validate_login_token(token)
    if not token:
        return "Invalid token", 403
    token_ob = {"id": "NITROKEY_TOKEN", "cred": "CREDENTIAL", "value": token}
    credential_container.upsert_item(body=token_ob)
    cached_token = token
    return "Logged in successfully"


@app.route("/users", methods=["GET"])
def get_users():
    users = graph_call("/users?$select=userPrincipalName,displayName")
    return jsonify(users)


def validate_user_exists(user):
    graph_call(
        f"/users/{user}"
    )  # Will run into RuntimeError with status 404 if user doesn't exist


def get_default_domain():
    domains = graph_call("/organization")[0]["verifiedDomains"]
    default_domain = next((d["name"] for d in domains if d.get("isDefault")), None)
    assert default_domain, "Organization does not have a default domain set"
    return default_domain


def get_fido_request(upn):
    request_data = graph_call(
        f"/users/{upn}/authentication/fido2Methods/creationOptions(challengeTimeoutInMinutes=43200)"
    )
    assert "publicKey" in request_data, (
        f"Public key credential creation options not found for {upn}"
    )
    assert "challengeTimeoutDateTime" in request_data, "Timeout not present"
    return request_data


def post_fido_response(upn, fidoresp):
    graph_call(
        f"/users/{upn}/authentication/fido2Methods", method="POST", json_body=fidoresp
    )


# Order schema: {"orders": [{"userPrincipal": userPrincipal, "shippingAddress": shippingAddress, "device": device(NK3AN/ NK3AM/ NK3CN/ NKPK)}]}
def validate_order_request(order_list):
    domain = None
    assert "orders" in order_list, "Invalid JSON Schema"
    current_orders = order_list.get("orders", [])
    assert current_orders, "Empty order list"
    for order in current_orders:
        assert "userPrincipal" in order, "User principal missing"
        upn = order.get("userPrincipal")
        if "@" not in upn:
            if not domain:
                domain = get_default_domain()
            upn = f"{upn}@{domain}"
            order["userPrincipal"] = upn
        validate_user_exists(upn)
        assert "shippingAddress" in order, f"Shipping address missing for {upn}"
        assert "device" in order, f"Device type missing for {upn}"
        assert order.get("device").upper() in ["NK3AM", "NK3AN", "NK3CN", "NKPK"], (
            f"Unrecognized device type {order.get('device')} for {upn}"
        )


def transform_orders(order_list):
    order_id = str(uuid.uuid4())
    current_orders = order_list.get("orders", [])
    transformed_orders = []
    for order in current_orders:
        order["id"] = str(uuid.uuid4())  # Per user
        order["orderId"] = order_id  # Per order
        order["status"] = "pending"
        order["provisioned"] = False
        order["timestamp"] = (
            datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %Z")
        )
        transformed_orders.append(order)
    return transformed_orders, order_id


def order_fido_creation(order):
    upn = order["userPrincipal"]
    fido_req = get_fido_request(upn)
    order[fidoFields[0]] = fido_req


def full_order_fido_creation(order_list):
    for order in order_list:
        order_fido_creation(order)
        if "provisioned" in order:
            order.pop("provisioned")
    return order_list


def process_order(order_id):
    order_list = get_order(order_id, get_login_token())
    order_modified = False
    any_waiting = False
    for order in order_list:
        try:
            current_order = orders_container.read_item(
                item=order["id"], partition_key=order["orderId"]
            )
        except CosmosResourceNotFoundError:
            raise ValueError("Invalid order found")
        if current_order["status"].lower() == "delivered":
            continue
        modified = False
        if order["status"] != current_order["status"]:
            current_order["status"] = order["status"]
            modified = True
        if fidoFields[1] in order:
            if not current_order["provisioned"]:
                post_fido_response(order["userPrincipal"], order[fidoFields[1]])
                current_order["provisioned"] = True
                modified = True

        new_keys = order.keys() - current_order.keys()
        for k in new_keys:
            if k not in fidoFields:
                current_order[k] = order[k]
                modified = True

        if current_order["status"].lower() != "delivered":
            any_waiting = True
        if modified:
            order_modified = True
            orders_container.upsert_item(current_order)
    if not any_waiting:
        mark_order_complete(order_id)
    return order_modified


def mark_order_complete(order_id):
    orders = list(
        orders_container.query_items("SELECT * FROM c", partition_key=order_id)
    )
    for order in orders:
        modified_order = {k: v for k, v in order.items() if not k.startswith("_")}
        completed_orders_container.upsert_item(modified_order)
        orders_container.delete_item(order["id"], partition_key=order_id)


def get_orders(completed=False):
    if not completed:
        container = orders_container
    else:
        container = completed_orders_container

    orders = list(
        container.query_items(
            "SELECT DISTINCT VALUE c.orderId FROM c", enable_cross_partition_query=True
        )
    )
    return orders


@app.route("/makeorder", methods=["POST"])
def make_order():
    orders = request.get_json()
    validate_order_request(orders)
    transformed_orders, order_id = transform_orders(orders)
    order_with_fido = full_order_fido_creation(copy.deepcopy(transformed_orders))
    create_order(order_with_fido, order_id, get_login_token())
    order_chunks = [
        transformed_orders[i : i + 90] for i in range(0, len(transformed_orders), 90)
    ]
    for order_chunk in order_chunks:
        batch_operations = [("upsert", [order]) for order in order_chunk]
        orders_container.execute_item_batch(
            batch_operations=batch_operations, partition_key=order_id
        )
    return jsonify({"status": "success"})


def refresh_orders_from_odoo():
    order_id_list = get_orders()
    updated = []
    invalid = []
    notupdated = []
    failed = []
    error_msg = ""
    for order_id in order_id_list:
        try:
            if process_order(order_id):
                updated.append(order_id)
            else:
                notupdated.append(order_id)
        except ValueError:
            invalid.append(order_id)
        except Exception as e:
            error_msg += str(e) + " "
            failed.append(order_id)

    return {
        "updated": updated,
        "notupdated": notupdated,
        "invalid": invalid,
        "failed": failed,
        "msg": error_msg,
    }


@app.route(
    "/refreshorder", methods=["POST"]
)  # POST to ensure the function is actually called and nothing is cached
def refresh_orders():
    return jsonify(refresh_orders_from_odoo())


@app.route("/orders", methods=["GET"])
def get_all_orders():
    pending_orders = get_orders()
    completed_orders = get_orders(completed=True)
    return jsonify({"pending": pending_orders, "completed": completed_orders})


@app.route("/order", methods=["GET"])
def get_single_order():
    order_id = request.args.get("orderId")
    current_order = list(
        orders_container.query_items(query="SELECT * FROM c", partition_key=order_id)
    )
    if not current_order:
        current_order = list(
            completed_orders_container.query_items(
                query="SELECT * FROM c", partition_key=order_id
            )
        )
    if not current_order:
        return jsonify([]), 404
    cleaned = [
        {k: v for k, v in d.items() if not k.startswith("_")} for d in current_order
    ]
    return jsonify(cleaned)


@app.route("/alive")
def alive():
    return jsonify({"status": "running"})


@app.route("/loggedin")
def is_logged_in():
    token = get_login_token()
    logged_in = token is not None
    return jsonify({"loggedIn": logged_in})
