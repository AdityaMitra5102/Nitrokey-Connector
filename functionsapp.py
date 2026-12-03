import os
from urllib.parse import quote
import time
import requests
from azure.identity import DefaultAzureCredential
from azure.cosmos import CosmosClient, PartitionKey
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
	try:
		token = credential_container.read_item(item = "NITROKEY_TOKEN", partition_key="CREDENTIAL").get("value", None)
	except CosmosResourceNotFoundError:
		token = None
	if token:
		#TODO: Add caching the validation response for 30 mins
		if not validate_login_token(token):
			token = None
	return token

def _internal_graph_call(path, method="GET", retry = 0):
	if retry > RETRY_THRESHOLD:
		raise RuntimeError("Too many retries")
	token = credential.get_token(f"{GRAPH_URL}/.default").token
	headers = {"Authorization": f"Bearer {token}"}
	r = requests.request(method, f"{GRAPH}{path}", headers=headers, timeout=30)
	if r.status_code == 429:
		retry_delay = int(r.headers.get('Retry-After', 10))
		time.sleep(retry_delay)
		return graph_call(path, method, retry=retry+1)
	if not r.ok:
		raise RuntimeError(f"Graph {r.status_code}: {r.text} (request-id={r.headers.get('request-id', '')})")
	return r.json()

def graph_call(path, method="GET"):
	value = []
	while path:
		data = _internal_graph_call(path, method)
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
	users = graph_call("/users").get("value")
	return jsonify(users)