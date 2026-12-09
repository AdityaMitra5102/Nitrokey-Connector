from pick import pick
from azure.identity import InteractiveBrowserCredential
from azure.mgmt.resource.resources import ResourceManagementClient
from azure.mgmt.subscription import SubscriptionClient

RESOURCE_GROUP_NAME = "Nitrokey-Connector-RG"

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

resource_client = ResourceManagementClient(credential, subscription_id)
poller = resource_client.resource_groups.begin_delete(RESOURCE_GROUP_NAME)
print(f"Rollback started: Deleting RG {RESOURCE_GROUP_NAME}")
poller.result()
print("Rollback completed")