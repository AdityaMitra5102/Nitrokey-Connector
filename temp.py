import uuid
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource import SubscriptionClient
from azure.mgmt.cosmosdb import CosmosDBManagementClient
from azure.mgmt.cosmosdb.models import SqlRoleAssignmentCreateUpdateParameters

RESOURCE_GROUP = "Nitrokey-Connector-RG"
ACCOUNT_NAME   = "cosmos-nk-connector-bc6e960d0c"
TENANT_ID      = None  # set if you're a guest in the tenant that owns the account

# ...0001 = Built-in Data Reader, ...0002 = Built-in Data Contributor
ROLE_GUID = "00000000-0000-0000-0000-000000000002"

# Sign in once via browser; the cred reuses the cached token afterwards
cred = InteractiveBrowserCredential(tenant_id=TENANT_ID)
record = cred.authenticate(scopes=["https://management.azure.com/.default"])
principal_id = record.home_account_id.split(".")[0]

# Pick the subscription from the account
subs = list(SubscriptionClient(cred).subscriptions.list())
if not subs:
    raise SystemExit("No subscriptions visible to this account")
if len(subs) > 1:
    print("Multiple subscriptions found, using the first:", [s.display_name for s in subs])
SUBSCRIPTION_ID = subs[0].subscription_id
print(f"Subscription: {subs[0].display_name} ({SUBSCRIPTION_ID})")
print(f"Principal: {principal_id} | user: {record.username}")

account_id = (
    f"/subscriptions/{SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}"
    f"/providers/Microsoft.DocumentDB/databaseAccounts/{ACCOUNT_NAME}"
)
role_def_id = f"{account_id}/sqlRoleDefinitions/{ROLE_GUID}"

client = CosmosDBManagementClient(cred, SUBSCRIPTION_ID)

# Skip if this principal already has the role at account scope (avoids duplicates on rerun)
existing = [
    ra for ra in client.sql_resources.list_sql_role_assignments(RESOURCE_GROUP, ACCOUNT_NAME)
    if ra.principal_id == principal_id
    and ra.role_definition_id.lower() == role_def_id.lower()
    and ra.scope.lower() == account_id.lower()
]
if existing:
    print("Role already assigned:", existing[0].name)
else:
    result = client.sql_resources.begin_create_update_sql_role_assignment(
        role_assignment_id=str(uuid.uuid4()),
        resource_group_name=RESOURCE_GROUP,
        account_name=ACCOUNT_NAME,
        create_update_sql_role_assignment_parameters=SqlRoleAssignmentCreateUpdateParameters(
            role_definition_id=role_def_id,
            scope=account_id,
            principal_id=principal_id,
        ),
    ).result()
    print("Assigned:", result.name)