import os
from urllib.parse import quote
import time
import requests
import uuid
from azure.identity import DefaultAzureCredential
from azure.cosmos import CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from flask import Flask, request, jsonify

GRAPH_URL = "https://graph.microsoft.com"
GRAPH = f"{GRAPH_URL}/beta"

RETRY_THRESHOLD = 5
database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
credential_container_name = "NITROKEY_TOKEN"

credential = DefaultAzureCredential()
cosmos_client = CosmosClient(os.environ["COSMOS_ENDPOINT"], credential=credential)

database = cosmos_client.get_database_client(database_name)
orders_container = database.get_container_client(orders_container_name)
credential_container = database.get_container_client(credential_container_name)


app = Flask(__name__)

def validate_login_token(token):
	#TODO: Validate Nitrokey login
	return True

def get_login_token():
	#TODO: Add caching the validation response for 30 mins
	try:
		token = credential_container.read_item(item = "NITROKEY_TOKEN", partition_key="CREDENTIAL").get("value", None)
	except CosmosResourceNotFoundError:
		token = None
	if token:
		if not validate_login_token(token):
			token = None
	return token

def _internal_graph_call(path, method, json_body, retry = 0):
	if retry > RETRY_THRESHOLD:
		raise RuntimeError("Too many retries")
	token = credential.get_token(f"{GRAPH_URL}/.default").token
	headers = {"Authorization": f"Bearer {token}"}
	if json_body:
		r = requests.request(method, f"{GRAPH}{path}", headers=headers, json=json_body, timeout=30)
	else:
		r = requests.request(method, f"{GRAPH}{path}", headers=headers, timeout=30)
	if r.status_code == 429:
		retry_delay = int(r.headers.get('Retry-After', 10))
		time.sleep(retry_delay)
		return _internal_graph_call(path, method, json_body, retry=retry+1)
	if not r.ok:
		raise RuntimeError(f"Graph {r.status_code}: {r.text} (request-id={r.headers.get('request-id', '')})")
	return r.json()

def graph_call(path, method="GET", json_body={}):
	value = []
	while path:
		data = _internal_graph_call(path, method, json_body)
		if "value" not in data: # Not using pagination
			return data
		value.extend(data.get("value", []))
		next_link = data.get("@odata.nextLink")
		path = next_link.removeprefix(GRAPH) if next_link else None
	return value

@app.route("/login", methods=["POST"])
def login_token():
	token = request.form.get("token", "")
	if not validate_login_token(token):
		return "Invalid token", 403
	token = {"id": "NITROKEY_TOKEN", "cred": "CREDENTIAL", "value": token}
	credential_container.upsert_item(body=token)
	return "Logged in successfully"

@app.route("/users", methods=["GET"])
def get_users():
	users = graph_call("/users")
	return jsonify(users)

def validate_user_exists(user):
	graph_call(f"/users/{user}") # Will run into RuntimeError with status 404 if user doesn't exist

def get_default_domain():
	domains = graph_call("/organization")[0]["verifiedDomains"]
	default_domain = next((d["name"] for d in domains if d.get("isDefault")), None)
	assert default_domain, "Organization does not have a default domain set"
	return default_domain

def get_fido_request(upn):
	request_data = graph_call(f"/users/{upn}/authentication/fido2Methods/creationOptions")
	assert "publicKey" in request_data, f"Public key credential creation options not found for {upn}"
	assert "challengeTimeoutDateTime" in request_data, "Timeout not present"
	return request_data

# Order schema: {"orders": [{"userPrincipal": userPrincipal, "shippingAddress": shippingAddress, "device": device(NK3AN/ NK3AM/ NK3CN/ NKPK)}]}
def validate_order_request(order_list):
	domain = None
	assert "orders" in order_list, "Invalid JSON Schema"
	current_orders = order_list.get("orders", [])
	assert current_orders, "Empty order list"
	for order in current_orders:
		assert "userPrincipal" in order, "User principal missing"
		upn = order.get("userPrincipal")
		if '@' not in upn:
			if not domain:
				domain = get_default_domain()
			upn = f"{upn}@{domain}"
			order["userPrincipal"] = upn
		validate_user_exists(upn)
		assert "shippingAddress" in order, f"Shipping address missing for {upn}"
		assert "device" in order, f"Device type missing for {upn}"
		assert order.get("device").upper() in ["NK3AM", "NK3AM", "NK3CN", "NKPK"], f"Unrecognized device type {order.get('device')} for {upn}"	

def transform_orders(order_list):
	order_id = str(uuid.uuid4())
	current_orders = order_list.get("orders", [])
	transformed_orders = []
	for order in current_orders:
		order["id"] = str(uuid.uuid4()) # Per user
		order["orderId"] = order_id # Per order
		order["status"] = "pending" # Keep it till pending until enrolled by NK HQ
		transformed_orders.append(order)
	return transformed_orders, order_id

def order_fido_creation(order):
	upn = order["userPrincipal"]
	fido_req = get_fido_request(upn)
	order["fidoRequest"] = fido_req

def full_order_fido_creation(order_list):
	for order in order_list:
		order_fido_creation(order)

@app.route("/makeorder", methods=["POST"])
def make_order():
	orders = request.get_json()
	validate_order_request(orders)
	transformed_orders, order_id = transform_orders(orders)

	# Add to cosmos db
	batch_operations = [("upsert", [order]) for order in transformed_orders]
	orders_container.execute_item_batch(batch_operations=batch_operations, partition_key =order_id)

	order_with_fido = full_order_fido_creation(transformed_orders)
	# Send this to Odoo API