from pick import pick
from datetime import datetime, timedelta, timezone
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource.resources import ResourceManagementClient
from azure.mgmt.subscription import SubscriptionClient
from azure.mgmt.cosmosdb import CosmosDBManagementClient
from azure.mgmt.cosmosdb.models import CreateUpdateOptions, SqlContainerCreateUpdateParameters, SqlContainerResource, SqlDatabaseCreateUpdateParameters, SqlDatabaseResource, Capability, ConsistencyPolicy, ContainerPartitionKey, DatabaseAccountCreateUpdateParameters, DefaultConsistencyLevel, Location, SqlRoleAssignmentCreateUpdateParameters
from azure.mgmt.web import WebSiteManagementClient
from azure.mgmt.web.models import  AppServicePlan, SkuDescription, Site, SiteConfig, NameValuePair, ManagedServiceIdentity, SiteSourceControl
from azure.mgmt.storage import StorageManagementClient
from azure.mgmt.storage.models import StorageAccountCreateParameters, Sku, Kind, MinimumTlsVersion

import requests
import hashlib
import uuid
import sys
import time

RESOURCE_GROUP_NAME = "Nitrokey-Connector-RG"

REPO_OWNER = "AdityaMitra5102"
REPO = "Nitrokey-Connector"
BRANCH = "main"

APP_URL = f"https://github.com/{REPO_OWNER}/{REPO}"

database_name = "NITROKEY_ORDERS"
orders_container_name = "ORDERS"
completed_orders_container_name = "COMPLETED_ORDERS"
credential_container_name = "NITROKEY_TOKEN"
APPLICATION_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e" # MS Graph CLI Tools ID https://learn.microsoft.com/en-us/troubleshoot/entra/entra-id/governance/verify-first-party-apps-sign-in
COSMOS_DATA_CONTRIBUTOR = "00000000-0000-0000-0000-000000000002" # Hardcoded from https://learn.microsoft.com/en-us/azure/cosmos-db/reference-data-plane-security 
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000" # Hardcoded from https://learn.microsoft.com/en-us/graph/permissions-overview
ENTRA_APP = "Nitrokey-Connector-Entra"
GRAPH_BASE = "https://graph.microsoft.com"
GRAPH = f"{GRAPH_BASE}/beta"
PERMISSIONS = ["User.Read.All", "UserAuthenticationMethod.ReadWrite.All"]
SECRET_VALIDITY_DAYS = 180
KEY_SECRET_NAME = "Nitrokey Connector Entra Auth Token"

DISABLE_ATTESTATION = True # Set this as false once Nitrokey is published to MDS and Microsoft uses it


# Step 1: Login
def login():
    show("Login with Azure credentials")
    credential = InteractiveBrowserCredential()
    subscription_client = SubscriptionClient(credential)
    sub_list = list(subscription_client.subscriptions.list())
    if len(sub_list) == 1:
        index = 0
    else:
        options = [f"{sub.display_name}: {sub.subscription_id}" for sub in sub_list]
        index = choose_menu(options, "Choose subscription")

    subscription_id = sub_list[index].subscription_id
    show(f"Subscription id: {subscription_id}")
    suffix = hashlib.sha256(subscription_id.encode()).hexdigest()[:10]
    record = credential.authenticate(scopes=["https://graph.microsoft.com/.default"])
    tenant_id = record.tenant_id
    show(f"Azure logged in with {record.username} at tenant {tenant_id}")
    return credential, subscription_id, subscription_client, suffix, tenant_id

def login_entra():
    show("Login with Entra credentials [may be same as Azure credentials if it is on same tenant]")
    entra_credential = InteractiveBrowserCredential(client_id = APPLICATION_ID)
    record = entra_credential.authenticate(scopes=["https://graph.microsoft.com/.default"])
    tenant_id = record.tenant_id
    show(f"Entra logged in with {record.username} at tenant {tenant_id}")
    return entra_credential, tenant_id

# Step 2: Get location
def get_location(subscription_id, subscription_client):
    locations = list(subscription_client.subscriptions.list_locations(subscription_id))
    options = [location.name for location in locations]
    index = choose_menu(options, "Choose location")
    location = locations[index].name
    show(f"Location chosen {location}")
    return location

# Step 3: Create RG
def create_rg(credential, subscription_id, location):
    resource_client = ResourceManagementClient(credential, subscription_id)
    for ns in ("Microsoft.Web", "Microsoft.DocumentDB"):
        resource_client.providers.register(ns)

    rg_result = resource_client.resource_groups.create_or_update(RESOURCE_GROUP_NAME, { "location": location })
    show(f"Resource Group created {rg_result.name} at {rg_result.location} region")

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
    show(f"Database account created: {cosmos_endpoint}")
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
    show(f"Database created {db_result.name}")


# Step 6: Create containers
def create_containers(cosmos_mgmt_client, cosmos_account):
    containers = [orders_container_name, completed_orders_container_name, credential_container_name]
    partition_keys = ["/orderId", "/orderId", "/cred"]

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
        show(f"Container created {container_result.name}")

def create_storage_account(credential, subscription_id, suffix, location):
    storage_client = StorageManagementClient(credential, subscription_id)
    storage_account_name = f"nkconnectorst{suffix}"
    params = StorageAccountCreateParameters(
        location=location,
        sku=Sku(name="Standard_LRS"),
        kind=Kind.STORAGE_V2,
        enable_https_traffic_only=True,
        minimum_tls_version=MinimumTlsVersion.TLS1_2,
        allow_blob_public_access=False
    )
    storage_account = storage_client.storage_accounts.begin_create(
        RESOURCE_GROUP_NAME,
        storage_account_name,
        params
    )
    storage_account.result()
    show(f"Storage account created {storage_account_name}")

    keys = storage_client.storage_accounts.list_keys(RESOURCE_GROUP_NAME, storage_account_name)

    storage_connection_string=(
        "DefaultEndpointsProtocol=https;"
        f"AccountName={storage_account_name};"
        f"AccountKey={keys['keys'][0].value};"
        "EndpointSuffix=core.windows.net"
    )
    show("Storage connection string generated")
    return storage_connection_string

def create_entra_app(entra_credential):
    token = entra_credential.get_token(
        f"{GRAPH_BASE}/Application.ReadWrite.All",
        f"{GRAPH_BASE}/AppRoleAssignment.ReadWrite.All"
    ).token
    session = requests.Session()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    session.headers.update(headers)

    sp_resp = session.get(f"{GRAPH}/servicePrincipals", params = {"$filter": f"appId eq '{GRAPH_APP_ID}'", "$select": "id,appId,appRoles"})
    graph_sp = sp_resp.json()["value"][0]
    graph_sp_id = graph_sp["id"]

    roles = {
        role["value"]: role["id"]
        for role in graph_sp["appRoles"]
        if "Application" in role["allowedMemberTypes"]
        and role["isEnabled"]
    }

    for permission in PERMISSIONS:
        assert permission in roles, "Persmission not available"

    app_creation_params = {
        "displayName": ENTRA_APP,
        "signInAudience": "AzureADMyOrg",
        "requiredResourceAccess": [
            {
                "resourceAppId": GRAPH_APP_ID,
                "resourceAccess": [
                    {
                        "id": roles[permission],
                        "type": "Role"
                    }
                    for permission in PERMISSIONS
                ]
            }
        ]
    }
    app_resp = session.post(f"{GRAPH}/applications", json = app_creation_params)
    app_resp.raise_for_status()
    app = app_resp.json()

    client_id = app["appId"]
    object_id = app["id"]

    sp_resp = session.post(f"{GRAPH}/servicePrincipals", json={"appId": client_id})
    sp_resp.raise_for_status()
    sp = sp_resp.json()
    sp_id = sp["id"]

    show("Entra App created")

    for permission in PERMISSIONS:
        perm_param = {
            "principalId": sp_id,
            "resourceId": graph_sp_id,
            "appRoleId": roles[permission]
        }
        perm_resp=session.post(f"{GRAPH}/servicePrincipals/{graph_sp_id}/appRoleAssignedTo", json=perm_param)
        perm_resp.raise_for_status()
        show(f"Granted {permission}")

    expiry = datetime.now(timezone.utc) + timedelta(days = SECRET_VALIDITY_DAYS)
    secret_params = {
        "passwordCredential": {
            "displayName": KEY_SECRET_NAME,
            "endDateTime": expiry.isoformat()
        }
    }
    secret_resp = session.post(f"{GRAPH}/applications/{object_id}/addPassword", json=secret_params)
    secret_resp.raise_for_status()
    client_secret = secret_resp.json()["secretText"]
    return client_id, client_secret

# Step 7: Create app
def create_app(suffix, credential, subscription_id, location, cosmos_endpoint, storage_string, cross_tenant, entra_client_id, entra_client_secret, entra_tenant):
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
                    NameValuePair(name="AzureWebJobsStorage", value=storage_string),
                    NameValuePair(name="AzureWebJobsFeatureFlags", value="EnableWorkerIndexing"),
                    NameValuePair(name="CROSS_TENANT", value="true" if cross_tenant else "false"),
                    NameValuePair(name="ENTRA_TENANT_ID", value=entra_tenant),
                    NameValuePair(name="ENTRA_CLIENT_ID", value=entra_client_id),
                    NameValuePair(name="ENTRA_CLIENT_SECRET", value=entra_client_secret)
                ],
            ),
        ),
    ).result()
    
    principal_id = app.identity.principal_id
    show(f"App created id: {principal_id}")
    app_url = f"https://{app_name}.azurewebsites.net"
    show(f"App URL {app_url}")
    return app_name, app_url, app_mgmt_client, principal_id

# Step 8: Deploy app
def deploy_app(app_name, app_mgmt_client):
    app_deployment = app_mgmt_client.web_apps.begin_create_or_update_source_control(
        RESOURCE_GROUP_NAME, app_name, 
        SiteSourceControl(repo_url = APP_URL, branch=BRANCH, is_manual_integration=True, is_git_hub_action=False),
    )
    app_deployment_result = app_deployment.result()
    try:
        app_mgmt_client.web_apps.sync_function_triggers(RESOURCE_GROUP_NAME, app_name)
    except Exception as e:
        pass
    show("App deployed")

# Step 9: CosmosDB Permissions
def cosmos_permissions(db_account, db_principal_id, cosmos_account, cosmos_mgmt_client, credential = None):
    scope = f"{db_account.id}/dbs/{database_name}"
    user_principal_id = None
    if credential is not None:
        record = credential.authenticate(scopes=["https://management.azure.com/.default"])
        user_principal_id = record.home_account_id.split(".")[0]
    principal_ids = [db_principal_id]
    if user_principal_id:
        principal_ids.append(user_principal_id)
    for principal_id in principal_ids:
        role_id = f"{db_account.id}/sqlRoleDefinitions/{COSMOS_DATA_CONTRIBUTOR}"
        assignment_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{principal_id}{scope}"))
        db_perms_poller=cosmos_mgmt_client.sql_resources.begin_create_update_sql_role_assignment(
            assignment_id, RESOURCE_GROUP_NAME, cosmos_account,
            SqlRoleAssignmentCreateUpdateParameters(
                role_definition_id=role_id, scope=scope, principal_id=principal_id
            )
        )
        db_perms_poller.result()
        show("Granted database permissions")    

def update_app_variables(app_mgmt_client, app_name, vars):
    settings = app_mgmt_client.web_apps.list_application_settings(RESOURCE_GROUP_NAME, app_name)
    settings.properties = settings.properties or {}
    settings.properties.update(vars)
    app_mgmt_client.web_apps.update_application_settings(RESOURCE_GROUP_NAME, app_name, settings)

def update_entra_variables(app_mgmt_client, app_name, client_id, client_secret):
    vars = {"ENTRA_CLIENT_ID": client_id, "ENTRA_CLIENT_SECRET": client_secret}
    update_app_variables(app_mgmt_client, app_name, vars)

# Step 11: Graph API Permissions
def graph_permissions(credential, principal_id):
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

    for name in PERMISSIONS:
        app_role_id = graph_roles[name]
        if app_role_id in current_perms:
            show(f"Permission {name} already granted")
            continue
        perm_assignment = {"principalId": principal_id, "resourceId": graph_resource_id, "appRoleId": app_role_id}
        perm_resp = requests.post(f"{GRAPH}/servicePrincipals/{principal_id}/appRoleAssignments", headers=h, json=perm_assignment)
        perm_resp.raise_for_status()
        show(f"Permission {name} granted")
    show("Permissions assigned")

# Step 12: Enable passkeys
def enable_passkeys(entra_credential):
    FIDO2_PATH = "/policies/authenticationMethodsPolicy/authenticationMethodConfigurations/fido2"
    token = entra_credential.get_token(f"{GRAPH_BASE}/Policy.ReadWrite.AuthenticationMethod").token
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    r = requests.get(GRAPH + FIDO2_PATH, headers=h)
    r.raise_for_status()
    cur = r.json()
    show("Current passkey config fetched")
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
            if DISABLE_ATTESTATION:
                p.setdefault("keyRestrictions", {"enforcementType": "allow", "aaGuids": []})["isEnforced"] = False
        body["passkeyProfiles"] = profiles
        default_id = cur.get("defaultPasskeyProfile") or profiles[0]["id"]
        body["includeTargets"] = [{"targetType": "group", "id": "all_users", "isRegistrationRequired": False, "allowedPasskeyProfiles": [default_id]}]
    else:
        if DISABLE_ATTESTATION:
            body["isAttestationEnforced"] = False
        body["keyRestrictions"] = {"isEnforced": False, "enforcementType": "block", "aaGuids": []}
        body["includeTargets"] = [{"targetType": "group", "id": "all_users", "isRegistrationRequired": False}]

    r = requests.patch(GRAPH+FIDO2_PATH, headers = h, json=body)
    r.raise_for_status()
    show("Passkeys enabled")

def test_function(app_mgmt_client, app_url, app_name):
    show("Waiting for app to start")
    keys = app_mgmt_client.web_apps.list_host_keys(RESOURCE_GROUP_NAME, app_name)
    key = keys.function_keys["default"]
    retry = 20
    delay = 20
    for _ in range(retry):
        try:
            resp = requests.get(f"{app_url}/alive", headers={"x-functions-key": key})
            resp.raise_for_status()
            show("Function alive")
            return
        except Exception as e:
            time.sleep(delay)
    raise ValueError("Deployment failed")

def test_function_users(app_mgmt_client, app_url, app_name):
    show("Waiting for app to connect to Entra")
    keys = app_mgmt_client.web_apps.list_host_keys(RESOURCE_GROUP_NAME, app_name)
    key = keys.function_keys["default"]
    retry = 20
    delay = 20
    for _ in range(retry):
        try:
            resp = requests.get(f"{app_url}/users", headers={"x-functions-key": key})
            resp.raise_for_status()
            show("User read passed")
            return
        except Exception as e:
            time.sleep(delay)
    raise ValueError("Cannot read users")

# Full chain
def deploy_connector(subscription_client, suffix, _credential, _entra_credential, _subscription_id, _azure_tenant, _entra_tenant):
    global credential, entra_credential, subscription_id, azure_tenant, entra_tenant
    credential = _credential
    entra_credential = _entra_credential
    subscription_id = _subscription_id
    azure_tenant = _azure_tenant
    entra_tenant = _entra_tenant
    show_status("Login successful")
    cross_tenant_deployment = azure_tenant!=entra_tenant
    prmpt = f"Do you want to deploy Nitrokey Connector on Azure tenant {azure_tenant}"
    if cross_tenant_deployment:
        prmpt = f"{prmpt} with users in Entra tenant {entra_tenant}"
        show("Cross tenant deployment will be performed. Azure and Entra are on different tenants.")
    prmpt = f"{prmpt}?"
    prmpt_cont = choose_bool(prmpt)
    if not prmpt_cont:
        return
    show_status("Getting location")
    location = get_location(subscription_id, subscription_client)
    show_status("Creating Resource Group")
    create_rg(credential, subscription_id, location)
    show_status("Creating Storage account")
    storage_string = create_storage_account(credential, subscription_id, suffix, location)
    show_status("Creating Database account")
    cosmos_account, cosmos_endpoint, cosmos_mgmt_client, db_account=create_cosmos_account(credential, suffix, subscription_id, location)
    show_status("Creating Database")
    create_db(cosmos_mgmt_client, cosmos_account)
    show_status("Creating Database containers")
    create_containers(cosmos_mgmt_client, cosmos_account)
    entra_client_id = ""
    entra_client_secret = ""
    if cross_tenant_deployment:
        show_status("Deleting existing Entra application")
        rollback_entra(entra_credential) # Delete previously existing apps
        show_status("Creating Entra Enterprise App Registration")
        entra_client_id, entra_client_secret = create_entra_app(entra_credential)
    show_status("Creating Azure function app")
    app_name, app_url, app_mgmt_client, principal_id = create_app(suffix, credential, subscription_id, location, cosmos_endpoint, storage_string, cross_tenant_deployment, entra_client_id, entra_client_secret, entra_tenant)
    show_status("Granting database permissions to app")
    cosmos_permissions(db_account, principal_id, cosmos_account, cosmos_mgmt_client, credential=credential)
    if not cross_tenant_deployment:
        show_status("Granting Entra permissions to app")
        graph_permissions(credential, principal_id)
    show_status("Enabling passkeys in tenant")
    enable_passkeys(entra_credential)
    show_status("Deploying Nitrokey Connector")
    deploy_app(app_name, app_mgmt_client)
    show_status("Waiting for Nitrokey Connector to come online")
    test_function(app_mgmt_client, app_url, app_name)
    show_status("Waiting for Nitrokey Connector to connect to users directory")
    test_function_users(app_mgmt_client, app_url, app_name)
    show_status("Deployment successful")
    return app_url

# Rollback
def rollback_entra(entra_credential):
    token = entra_credential.get_token(f"{GRAPH_BASE}/Application.ReadWrite.All").token
    headers = {"Authorization": f"Bearer {token}"}
    search_params = {
        "$filter": f"displayName eq '{ENTRA_APP}'",
        "$select": "id,appId,displayName"
    }
    search_resp = requests.get(f"{GRAPH}/applications", headers = headers, params=search_params)
    search_resp.raise_for_status()
    apps = search_resp.json()["value"]
    for app in apps:
        app_id =app["id"]
        name = app["displayName"]
        resp = requests.delete(f"{GRAPH}/applications/{app_id}", headers=headers)
        resp.raise_for_status()
        show(f"Deleted {name} from Entra")

def rollback_azure(credential, subscription_id):
    try:
        resource_client = ResourceManagementClient(credential, subscription_id)
        poller = resource_client.resource_groups.begin_delete(RESOURCE_GROUP_NAME)
        show(f"Azure Rollback started: Deleting RG {RESOURCE_GROUP_NAME}")
        poller.result()
        show("Azure rollback completed")
    except Exception as e:
        show(str(e))

def init_credentials():
    global credential, entra_credential
    credential = None
    entra_credential = None

def login_required_for_rollback():
    global credential, entra_credential, subscription_id, azure_tenant, entra_tenant
    if not credential and not entra_credential:
        return None
    return credential, entra_credential, subscription_id, azure_tenant, entra_tenant

def perform_rollback(credential, entra_credential, subscription_id, azure_tenant, entra_tenant):
    cross_tenant = azure_tenant != entra_tenant
    rollback_confirmation = choose_bool(f"This is a destructive activity. This will delete the {'Entra Application and ' if cross_tenant else ''}Azure Resource Group. Continue?")
    if not rollback_confirmation:
        return
    if cross_tenant:
        show("Cross tenant deployment was used")
        try:
            show_status("Rolling back Entra Enterprise App Registrations")
            rollback_entra(entra_credential)
            show("Entra rollback completed")  
        except Exception as e:
            show(str(e))
    show_status("Rolling back Azure Resource Group")
    rollback_azure(credential, subscription_id)
    show_status("Rollback completed")
    show("Passkeys policy was not reverted")

# Update tokens

def update_cross_tenant_secrets(credential, entra_credential, subscription_id, azure_tenant, entra_tenant):
    if azure_tenant == entra_tenant:
        show("Same tenant deployment does not use tokens")
        return
    conf = choose_bool("Nitrokey Connector will be unavailable till the secrets update. Continue?")
    if not conf:
        return
    show_status("Updating tokens for Nitrokey Connector")
    token = entra_credential.get_token(f"{GRAPH_BASE}/Application.ReadWrite.All").token
    headers = {"Authorization": f"Bearer {token}"}
    session = requests.Session()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    session.headers.update(headers)
    search_params = {
        "$filter": f"displayName eq '{ENTRA_APP}'",
        "$select": "id,appId,displayName"
    }
    search_resp = session.get(f"{GRAPH}/applications", params=search_params)
    search_resp.raise_for_status()
    apps = search_resp.json()["value"]
    if len(apps) < 1:
        show("No Entra Application available to update")
        return
    entra_app = apps[0]
    client_id = entra_app["appId"]
    object_id = entra_app["id"]
    show("Entra app selected")
    expiry = datetime.now(timezone.utc) + timedelta(days = SECRET_VALIDITY_DAYS)
    app_resp = session.get(f"{GRAPH}/applications/{object_id}", params = {"$select": "passwordCredentials"})
    app_resp.raise_for_status()
    for cred in app_resp.json()["passwordCredentials"]:
        if cred["displayName"] == KEY_SECRET_NAME:
            del_params = {"keyId": cred["keyId"]}
            del_resp=session.post(f"{GRAPH}/applications/{object_id}/removePassword", json=del_params)
            del_resp.raise_for_status()
            show("Revoked current token")


    secret_params = {
        "passwordCredential": {
            "displayName": KEY_SECRET_NAME,
            "endDateTime": expiry.isoformat()
        }
    }
    secret_resp = session.post(f"{GRAPH}/applications/{object_id}/addPassword", json=secret_params)
    secret_resp.raise_for_status()
    show("New token created")
    client_secret = secret_resp.json()["secretText"]
    app_mgmt_client = WebSiteManagementClient(credential, subscription_id)
    suffix = hashlib.sha256(subscription_id.encode()).hexdigest()[:10]
    app_name = f"nitrokey-connector-app-{suffix}"
    app_url = f"https://{app_name}.azurewebsites.net"
    update_entra_variables(app_mgmt_client, app_name, client_id, client_secret)
    show("Credentials updated")
    show_status("Waiting for NItrokey Connector to update")
    test_function_users(app_mgmt_client, app_url, app_name)
    show_status("Secrets update complete")

def enable_ui(show_func, show_status_func, choose_menu_func, choose_bool_func):
    global show, show_status, choose_menu, choose_bool
    show = show_func
    show_status = show_status_func
    choose_menu = choose_menu_func
    choose_bool = choose_bool_func