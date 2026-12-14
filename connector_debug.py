from flask import *
import os
from azure.identity import DefaultAzureCredential, ClientSecretCredential
from azure.cosmos import CosmosClient
import traceback

app = Flask(__name__)
database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
credential_container_name = "NITROKEY_TOKEN"
@app.route("/testdb")
def test_db():
    cosmos_endpt = os.environ.get("COSMOS_ENDPOINT", "err endpt")
    try:
        
        credential = DefaultAzureCredential()
        cosmos_client = CosmosClient(cosmos_endpt, credential=credential)

        database = cosmos_client.get_database_client(database_name)
        orders_container = database.get_container_client(orders_container_name)
        credential_container = database.get_container_client(credential_container_name)
        return "true"
    except Exception as e:
        tb_str = traceback.format_exc()
        return f"{cosmos_endpt}\n {tb_str}", 500

@app.route("/alive")
def alive():
    return jsonify({"status": "running"})

def refresh_orders_from_odoo():
    print("OK")