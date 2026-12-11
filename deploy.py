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
import sys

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
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000" # Hardcoded from https://learn.microsoft.com/en-us/graph/permissions-overview

GRAPH_BASE = "https://graph.microsoft.com"
GRAPH = f"{GRAPH_BASE}/beta"

# Step 1: Login
def login():
    print("Login with Azure credentials")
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
    return credential, subscription_id, subscription_client, suffix

# Step 2: Get location
def get_location(subscription_id, subscription_client):
    locations = list(subscription_client.subscriptions.list_locations(subscription_id))
    options = [location.name for location in locations]
    _, index = pick(options, "Choose location", indicator = "=>", default_index=0)
    location = locations[index].name
    return location

# Step 3: Create RG
def create_rg(credential, subscription_id, location):
    resource_client = ResourceManagementClient(credential, subscription_id)
    for ns in ("Microsoft.Web", "Microsoft.DocumentDB"):
        resource_client.providers.register(ns)

    rg_result = resource_client.resource_groups.create_or_update(RESOURCE_GROUP_NAME, { "location": location })
    print(f"Resource Group created {rg_result.name} at {rg_result.location} region")

# Step 4: Create DB Account
def create_cosmos_account(credential, suffix, subscription_id, location):
    cosmos_account = f"cosmos-nk-connector-{suffix}"
    cosmos_mgmt_client = CosmosDBManagementClient(credential, subscription_id)

    db_account_params = {
        "location": location,
        "kind": "GlobalDocumentDB",
        "properties": {
            "databaseAccountOfferType": "Standard",
            "capacityMode": "Serverless",
            "locations": [
                {
                    "locationName": location,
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
    return cosmos_account, cosmos_endpoint, cosmos_mgmt_client, db_account

# Step 5: Create Database
def create_db(cosmos_mgmt_client, cosmos_account):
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


# Step 6: Create containers
def create_containers(cosmos_mgmt_client, cosmos_account):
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

# Step 7: Create app
def create_app(suffix, credential, subscription_id, location, cosmos_endpoint):
    app_name = f"nitrokey-connector-app-{suffix}"
    app_mgmt_client = WebSiteManagementClient(credential, subscription_id)
    plan_name = "nk-connector-app-plan"

    plan = app_mgmt_client.app_service_plans.begin_create_or_update(
        RESOURCE_GROUP_NAME, plan_name,
        AppServicePlan(location = location, reserved = True, sku=SkuDescription(name="B1", tier="Basic"))
    ).result()

    app = app_mgmt_client.web_apps.begin_create_or_update(
        RESOURCE_GROUP_NAME, app_name,
        Site(
            location = location,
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
    return app_name, app_mgmt_client, principal_id

# Step 8: Deploy app
def deploy_app(app_name, app_mgmt_client):
    app_deployment = app_mgmt_client.web_apps.begin_create_or_update_source_control(
        RESOURCE_GROUP_NAME, app_name, 
        SiteSourceControl(repo_url = APP_URL, branch=BRANCH, is_manual_integration=True, is_git_hub_action=False),
    )
    app_deployment_result = app_deployment.result()
    print("App deployed")

# Step 9: CosmosDB Permissions
def cosmos_permissions(db_account, principal_id, cosmos_account, cosmos_mgmt_client):
    scope = f"{db_account.id}/dbs/{database_name}"
    role_id = f"{db_account.id}/sqlRoleDefinitions/{COSMOS_DATA_CONTRIBUTOR}"
    assignment_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{principal_id}{scope}"))
    db_perms_poller=cosmos_mgmt_client.sql_resources.begin_create_update_sql_role_assignment(
        assignment_id, RESOURCE_GROUP_NAME, cosmos_account,
        SqlRoleAssignmentCreateUpdateParameters(
            role_definition_id=role_id, scope=scope, principal_id=principal_id
        )
    )
    db_perms_poller.result()
    print("Granted database permissions")

# Step 10: Set up schedule to update
# TODO

# Step 11: Graph API Permissions
def graph_permissions(credential, principal_id):
    PERMS = ["User.Read.All", "UserAuthenticationMethod.ReadWrite.All"]
    token = credential.get_token(f"{GRAPH_BASE}/.default").token
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    sp_resp = requests.get(f"{GRAPH}/servicePrincipals(appId='{GRAPH_APP_ID}')", params={"$select": "id,appRoles"}, headers=h)
    sp_resp.raise_for_status()
    graph_sp = sp_resp.json()
    graph_resource_id = graph_sp["id"]
    graph_roles = {role["value"]: role["id"] for role in graph_sp["appRoles"] if "Application" in role["allowedMemberTypes"]}

    current_perms_resp = requests.get(f"{GRAPH}/servicePrincipals/{principal_id}/appRoleAssignments", headers=h)
    current_perms_resp.raise_for_status()
    current_perms = {perm["appRoleId"] for perm in current_perms_resp.json()["value"]}

    for name in PERMS:
        app_role_id = graph_roles[name]
        if app_role_id in current_perms:
            print(f"Permission {name} already granted")
            continue
        perm_assignment = {"principalId": principal_id, "resourceId": graph_resource_id, "appRoleId": app_role_id}
        perm_resp = requests.post(f"{GRAPH}/servicePrincipals/{principal_id}/appRoleAssignments", headers=h, json=perm_assignment)
        perm_resp.raise_for_status()
        print(f"Permission {name} granted")
    print("Permissions assigned")

# Step 12: Enable passkeys
def enable_passkeys():
    print("Login again with permissions for Entra")
    entra_credential = InteractiveBrowserCredential(client_id = APPLICATION_ID)
    FIDO2_PATH = "/policies/authenticationMethodsPolicy/authenticationMethodConfigurations/fido2"
    token = entra_credential.get_token(f"{GRAPH_BASE}/Policy.ReadWrite.AuthenticationMethod").token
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
    print("Passkeys enabled")

# Full chain
def deploy_connector():
    global credential, subscription_id
    credential, subscription_id, subscription_client, suffix = login()
    location = get_location(subscription_id, subscription_client)
    create_rg(credential, subscription_id, location)
    cosmos_account, cosmos_endpoint, cosmos_mgmt_client, db_account=create_cosmos_account(credential, suffix, subscription_id, location)
    create_db(cosmos_mgmt_client, cosmos_account)
    create_containers(cosmos_mgmt_client, cosmos_account)
    app_name, app_mgmt_client, principal_id = create_app(suffix, credential, subscription_id, location, cosmos_endpoint)
    deploy_app(app_name, app_mgmt_client)
    cosmos_permissions(db_account, principal_id, cosmos_account, cosmos_mgmt_client)
    enable_passkeys()
    graph_permissions(credential, principal_id)

# Rollback
def rollback():
    global credential, subscription_id
    if not credential:
        credential, subscription_id, _, _ = login()
    resource_client = ResourceManagementClient(credential, subscription_id)
    poller = resource_client.resource_groups.begin_delete(RESOURCE_GROUP_NAME)
    print(f"Rollback started: Deleting RG {RESOURCE_GROUP_NAME}")
    poller.result()
    print("Rollback completed")
    print("Passkeys policy was not reverted")

def main():
    global credential
    credential = None
    if "--deploy" in sys.argv and "--rollback" in sys.argv:
        raise ValueError("Cannot deploy and rollback together")
    if "--deploy" not in sys.argv and "--rollback" not in sys.argv:
        print("Use --deploy or --rollback for deploying Nitrokey Connector or rolling back a failed process")
    if "--rollback" in sys.argv:
        rollback()
    if "--deploy" in sys.argv:
        try:
            deploy_connector()
        except Exception as e:
            print(f"Deployment failed: {e}")
            _, index = pick(["No", "Yes"], "Nitrokey Connector deployment failed. Rollback?", indicator="=>", default_index=0)
            if index == 1:
                rollback()

if __name__ == '__main__':
    main()