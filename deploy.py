import uuid
from pick import pick
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource import ResourceManagementClient, SubscriptionClient
from azure.mgmt.cosmosdb import CosmosDBManagementClient
from azure.mgmt.cosmosdb.models import Capability, ConsistencyPolicy, ContainerPartitionKey, DatabaseAccountCreateUpdateParameters, DefaultConsistencyLevel, Location
from azure.cosmos import CosmosClient, PartitionKey
import requests

RESOURCE_GROUP_NAME = "Nitrokey-Connector-RG"
LOCATION = "germanynorth" # TODO: Take from args

database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
credential_container_name = "NITROKEY_TOKEN"

GRAPH = "https://graph.microsoft.com/beta"

# Step 1: Login
credential = InteractiveBrowserCredential()
subscription_client = SubscriptionClient(credential)

sub_list = subscription_client.subscriptions.list()
if len(sub_list) == 1:
    index = 0
else:
    options = [f"{sub.display_name}: {sub.subscription_id}" for sub in sub_list]
    _, index = pick(options, "Choose subscription", indicator="=>", default_index=0)

subscription_id = sub_list[index].subscription_id
print(f"Subscription id: {subscription_id}")

# Step 2: Create RG
resource_client = ResourceManagementClient(credential, subscription_id)
rg_result = resource_client.resource_groups.create_or_update(RESOURCE_GROUP_NAME, { "location": LOCATION })
print(f"Resource Group created {rg_result.name} at {rg_result.location} region")

# Step 3: Create DB Account
cosmos_account = f"{str(uuid.uuid4())}-cosmos"
cosmos_mgmt_client = CosmosDBManagementClient(credential, subscription_id)

db_params = DatabaseAccountCreateUpdateParameters(
    location=LOCATION,
    kind="GlobalDocumentDB",
    database_account_offer_type="Standard",
    locations=[Location(location_name=LOCATION, failover_priority=0, is_zone_redundant=False)],
    consistency_policy=ConsistencyPolicy(default_consistency_level=DefaultConsistencyLevel.SESSION),
    enable_free_tier=False,
    capabilities=[Capability(name="EnableServless")],
    disable_local_auth=True
)

db_account_poller=cosmos_mgmt_client.database_accounts.begin_create_or_update(resource_group_name = RESOURCE_GROUP_NAME, account_name = cosmos_account, create_update_parameters=db_params,)
db_account = db_account_poller.result()
cosmos_endpoint = db_account.document_endpoint

# Step 4: Create Database
cosmos_client = CosmosClient(cosmos_endpoint, credential)
database = cosmos_client.create_database_if_not_exists(id=database_name)

# Step 5: Create containers
database.create_container_if_not_exists(id=orders_container_name, partition_key=PartitionKey(path="/orderId"))
database.create_container_if_not_exists(id=credential_container_name, partition_key=PartitionKey(path="/CREDENTIAL"))

# Step 6: Enable passkeys
FIDO2_PATH = "/policies/authenticationMethodsPolicy/authenticationMethodConfigurations/fido2"
token = credential.get_token("https://graph.microsoft.com/Policy.ReadWrite.AuthenticationMethod").token
h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
r = requests.get(GRAPH + FIDO2_PATH, headers=h)
r.raise_for_status()
cur = r.json()
body = {
    "@odata.type": "#microsoft.graph.fido2AuthenticationMethodConfiguration",
    "state": "enabled",
    "isSelfServiceRegistrationAllowed": True,
    "excludeTargets": [],
}
profiles = cur.get("passkeyProfiles", [])
if profiles:
    for p in profiles:
        p["attestationEnforcement"] = "disabled"
        p.setdefault("keyRestrictions", {"enforcementType": "allow", "aaGuids": []})["isEnforced"] = False
    body["passkeyProfiles"] = profiles
    default_id = cur.get("defaultPasskeyProfile") or profiles[0]["id"]
    body["includeTargets"] = [{"targetType": "group", "id": "all_users", "isRegistrationRequired": False, "allowedPasskeyProfiles": [default_id]}]
else:
    body["isAttestationEnforced"] = False
    body["keyRestrictions"] = {"isEnforced": False, "enforcementType": "block", "aaGuids": []}
    body["includeTargets"] = [{"targetType": "group", "id": "all_users", "isRegistrationRequired": False}]

r = requests.patch(GRAPH+FIDO2_PATH, headers = h, json=body)
r.raise_for_status()