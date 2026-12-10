from pick import pick
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource.resources import ResourceManagementClient
from azure.mgmt.subscription import SubscriptionClient
from azure.mgmt.cosmosdb import CosmosDBManagementClient
from azure.mgmt.cosmosdb.models import CreateUpdateOptions, SqlContainerCreateUpdateParameters, SqlContainerResource, SqlDatabaseCreateUpdateParameters, SqlDatabaseResource, Capability, ConsistencyPolicy, ContainerPartitionKey, DatabaseAccountCreateUpdateParameters, DefaultConsistencyLevel, Location, SqlRoleAssignmentCreateUpdateParameters
from azure.mgmt.web import WebSiteManagementClient
from azure.mgmt.web.models import  AppServicePlan, SkuDescription, Site, SiteConfig, NameValuePair, ManagedServiceIdentity, SiteSourceControl
import requests
import hashlib
import uuid

RESOURCE_GROUP_NAME = "Nitrokey-Connector-RG"

REPO_OWNER = "AdityaMitra5102"
REPO = "Nitrokey-Connector"
BRANCH = "main"

APP_URL = f"https://github.com/{REPO_OWNER}/{REPO}"

database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
credential_container_name = "NITROKEY_TOKEN"
APPLICATION_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e" # MS Graph CLI Tools ID https://learn.microsoft.com/en-us/troubleshoot/entra/entra-id/governance/verify-first-party-apps-sign-in
COSMOS_DATA_CONTRIBUTOR = "00000000-0000-0000-0000-000000000002" # Hardcoded from https://learn.microsoft.com/en-us/azure/cosmos-db/reference-data-plane-security 

GRAPH = "https://graph.microsoft.com/beta"

# Step 1: Login
credential = InteractiveBrowserCredential()

subscription_client = SubscriptionClient(credential)

sub_list = list(subscription_client.subscriptions.list())

if len(sub_list) == 1:
    index = 0
else:
    options = [f"{sub.display_name}: {sub.subscription_id}" for sub in sub_list]
    _, index = pick(options, "Choose subscription", indicator="=>", default_index=0)

subscription_id = sub_list[index].subscription_id
print(f"Subscription id: {subscription_id}")

suffix = hashlib.sha256(subscription_id.encode()).hexdigest()[:10]


locations = list(subscription_client.subscriptions.list_locations(subscription_id))
options = [location.name for location in locations]
_, index = pick(options, "Choose location", indicator = "=>", default_index=0)
LOCATION = locations[index].name


# Step 2: Create RG
resource_client = ResourceManagementClient(credential, subscription_id)
for ns in ("Microsoft.Web", "Microsoft.DocumentDB"):
    resource_client.providers.register(ns)

rg_result = resource_client.resource_groups.create_or_update(RESOURCE_GROUP_NAME, { "location": LOCATION })
print(f"Resource Group created {rg_result.name} at {rg_result.location} region")

# Step 3: Create DB Account
cosmos_account = f"cosmos-nk-connector-{suffix}"
cosmos_mgmt_client = CosmosDBManagementClient(credential, subscription_id)

db_account_params = {
    "location": LOCATION,
    "kind": "GlobalDocumentDB",
    "properties": {
        "databaseAccountOfferType": "Standard",
        "capacityMode": "Serverless",
        "locations": [
            {
                "locationName": LOCATION,
                "failoverPriority": 0,
                "isZoneRedundant": False
            }
        ],
        "consistencyPolicy": {
            "defaultConsistencyLevel": "Session"
        },
        "enableFreeTier": True,
        "disableLocalAuth": True
    }
}
db_account_poller=cosmos_mgmt_client.database_accounts.begin_create_or_update(resource_group_name = RESOURCE_GROUP_NAME, account_name = cosmos_account, create_update_parameters=db_account_params,)
db_account = db_account_poller.result()
cosmos_endpoint = db_account.document_endpoint
print(f"Database account created: {cosmos_endpoint}")

# Step 4: Create Database
db_params = SqlDatabaseCreateUpdateParameters(
    resource = SqlDatabaseResource(id = database_name),
)

db_poller = cosmos_mgmt_client.sql_resources.begin_create_update_sql_database(
    resource_group_name = RESOURCE_GROUP_NAME,
    account_name = cosmos_account,
    database_name=database_name,
    create_update_sql_database_parameters = db_params,
)
db_result = db_poller.result()
print(f"Database created {db_result.name}")


# Step 5: Create containers
containers = [orders_container_name, credential_container_name]
partition_keys = ["/orderId", "/CREDENTIAL"]

for i in range(len(containers)):
    container_params = SqlContainerCreateUpdateParameters(
        resource = SqlContainerResource(
            id = containers[i],
            partition_key = ContainerPartitionKey(paths=[partition_keys[i]], kind="Hash"),
        )
    )

    container_poller = cosmos_mgmt_client.sql_resources.begin_create_update_sql_container(
        resource_group_name = RESOURCE_GROUP_NAME,
        account_name = cosmos_account,
        database_name = database_name,
        container_name = containers[i],
        create_update_sql_container_parameters = container_params,
    )

    container_result = container_poller.result()
    print(f"Container created {container_result.name}")

# Step 6: Create app
app_name = f"nitrokey-connector-app-{suffix}"
app_mgmt_client = WebSiteManagementClient(credential, subscription_id)
plan_name = "nk-connector-app-plan"

plan = app_mgmt_client.app_service_plans.begin_create_or_update(
    RESOURCE_GROUP_NAME, plan_name,
    AppServicePlan(location = LOCATION, reserved = True, sku=SkuDescription(name="B1", tier="Basic"))
).result()

app = app_mgmt_client.web_apps.begin_create_or_update(
    RESOURCE_GROUP_NAME, app_name,
    Site(
        location = LOCATION,
        kind = "functionapp,linux",
        reserved = True,
        server_farm_id = plan.id,
        https_only = True,
        identity = ManagedServiceIdentity(type="SystemAssigned"),
        site_config=SiteConfig(
            linux_fx_version = "Python|3.11",
            always_on = True,
            app_settings = [
                NameValuePair(name="FUNCTIONS_EXTENSION_VERSION", value="~4"),
                NameValuePair(name="FUNCTIONS_WORKER_RUNTIME", value="python"),
                NameValuePair(name="SCM_DO_BUILD_DURING_DEPLOYMENT", value="true"),
                NameValuePair(name="AzureWebJobsSecretStorageType", value="files"),
                NameValuePair(name="ENABLE_ORYX_BUILD", value="true"),
                NameValuePair(name="COSMOS_ENDPOINT", value=cosmos_endpoint),
                NameValuePair(name="WEBSITE_RUN_FROM_PACKAGE", value="true"),
            ],
        ),
    ),
).result()
principal_id = app.identity.principal_id
print(f"App created id: {principal_id}")
print(f"App URL https://{app_name}.azurewebsites.net")

# Step 7: Deploy app
app_deployment = app_mgmt_client.web_apps.begin_create_or_update_source_control(
    RESOURCE_GROUP_NAME, app_name, 
    SiteSourceControl(repo_url = APP_URL, branch=BRANCH, is_manual_integration=True, is_git_hub_action=False),
)
app_deployment_result = app_deployment.result()
print("App deployed")

# Step 8: CosmosDB Permissions
scope = f"{db_account.id}/dbs/{database_name}"
role_id = f"{db_account.id}/sqlRoleDefinitions/{COSMOS_DATA_CONTRIBUTOR}"
assignment_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{principal_id}{scope}"))
db_perms_poller=cosmos_mgmt_client.sql_resources.begin_create_update_sql_role_assignment(
    assignment_id, RESOURCE_GROUP_NAME, cosmos_account,
    SqlRoleAssignmentCreateUpdateParameters(
        role_definition_id=role_id, scope=scope, principal_id=principal_id
    )
)
db_perms = db_perms_poller.result()
print("Granted database permissions")

# Step 9: Graph API Permissions


# Step 10: Enable passkeys
print("Login again with permissions for Entra")
entra_credential = InteractiveBrowserCredential(client_id = APPLICATION_ID)
FIDO2_PATH = "/policies/authenticationMethodsPolicy/authenticationMethodConfigurations/fido2"
token = entra_credential.get_token("https://graph.microsoft.com/Policy.ReadWrite.AuthenticationMethod").token
h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
r = requests.get(GRAPH + FIDO2_PATH, headers=h)
r.raise_for_status()
cur = r.json()
print("Current passkey config fetched")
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
print("Passkey enabled")
