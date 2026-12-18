from azure.identity import InteractiveBrowserCredential
from azure.mgmt.subscription import SubscriptionClient
from azure.mgmt.web import WebSiteManagementClient
import hashlib
import requests
import sys

def find_function_app():
    print("Login with Azure")
    credential = InteractiveBrowserCredential()
    record = credential.authenticate(scopes=["https://graph.microsoft.com/.default"])
    tenant_id = record.tenant_id
    print(f"Logged in with {record.username} at tenant {tenant_id}")
    
    matches = []
    for sub in SubscriptionClient(credential).subscriptions.list():
        client = WebSiteManagementClient(credential, sub.subscription_id)
        suffix = hashlib.sha256(sub.subscription_id.encode()).hexdigest()[:10]
        name = f"nitrokey-connector-app-{suffix}"
        for site in client.web_apps.list():
            if "functionapp" in (site.kind or "") and name.lower() in site.name.lower():
                matches.append((client, site))

    if not matches:
        raise LookupError(f"No function app matching '{name}'")
    if len(matches) > 1:
        print("Multiple matches:", [s.name for _, s in matches])

    client, site = matches[0]
    rg = site.id.split("/")[4]
    keys = client.web_apps.list_host_keys(rg, site.name)

    url = f"https://{site.default_host_name}"
    key = keys.function_keys["default"]   # host-level function key
    return url, key

def test(key, url):
    r = requests.get(
        f"{url}/loggedin",
        headers={"x-functions-key": key},
    )
    r.raise_for_status()
    print(r.text)

    r = requests.get(
        f"{url}/getToken",
        headers={"x-functions-key": key},
    )
    #r.raise_for_status()
    print(r.status_code, "   ", r.text)
    
    r = requests.post(
        f"{url}/refreshorder",
        headers={"x-functions-key": key},
    )
    r.raise_for_status()
    print(r.text)

def main():
    url, key = find_function_app()
    if "--test" in sys.argv:
        test(key, url)
    else:
        print("Key: ", key)
        print("URL: ", url)

if __name__=='__main__':
    main()
