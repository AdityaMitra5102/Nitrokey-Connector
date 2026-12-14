from azure.identity import InteractiveBrowserCredential
from datetime import datetime, timedelta, timezone
import requests
import json
import base64

APPLICATION_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"
APP_NAME = "Authentication Management App"
SECRET_VALIDITY_DAYS = 180

PERMISSIONS = [
    "User.Read.All",
    "UserAuthenticationMethod.ReadWrite.All"
]

GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"

# Authenticate interactively
credential = InteractiveBrowserCredential(
    client_id=APPLICATION_ID
)

token = credential.get_token(
    "https://graph.microsoft.com/Application.ReadWrite.All",
    "https://graph.microsoft.com/AppRoleAssignment.ReadWrite.All"
).token

# Extract tenant ID from token for inspection
payload = token.split(".")[1]
payload += "=" * (-len(payload) % 4)
claims = json.loads(base64.urlsafe_b64decode(payload))

tenant_id = claims["tid"]

print(f"[+] Tenant ID: {tenant_id}")
print(f"[+] Account: {claims.get('preferred_username', 'Unknown')}")
print(f"[+] Scopes: {claims.get('scp')}")

if input("\nProceed in this tenant? [y/N]: ").lower() != "y":
    raise SystemExit("Cancelled")

# Initialize Graph session
session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {token}",
    "Content-Type": "application/json"
})


def graph_request(method, endpoint, **kwargs):
    response = session.request(
        method,
        f"{GRAPH}/{endpoint}",
        timeout=30,
        **kwargs
    )

    if not response.ok:
        raise RuntimeError(
            f"{method} {endpoint}\n"
            f"{response.status_code}: {response.text}"
        )

    return response.json() if response.content else None


# Find Microsoft Graph service principal
graph_sp = graph_request(
    "GET",
    "servicePrincipals",
    params={
        "$filter": f"appId eq '{GRAPH_APP_ID}'",
        "$select": "id,appId,appRoles"
    }
)["value"][0]

graph_sp_id = graph_sp["id"]

# Resolve application permission IDs
roles = {
    role["value"]: role["id"]
    for role in graph_sp["appRoles"]
    if "Application" in role["allowedMemberTypes"]
    and role["isEnabled"]
}

for permission in PERMISSIONS:
    if permission not in roles:
        raise ValueError(f"Unknown permission: {permission}")

    print(f"[+] Resolved permission: {permission}")


# Create application registration
app = graph_request(
    "POST",
    "applications",
    json={
        "displayName": APP_NAME,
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
)

client_id = app["appId"]
object_id = app["id"]

print(f"[+] Application created: {client_id}")


# Create enterprise application
sp = graph_request(
    "POST",
    "servicePrincipals",
    json={
        "appId": client_id
    }
)

sp_id = sp["id"]

print(f"[+] Service principal created: {sp_id}")


# Grant admin consent for application permissions
for permission in PERMISSIONS:
    graph_request(
        "POST",
        f"servicePrincipals/{graph_sp_id}/appRoleAssignedTo",
        json={
            "principalId": sp_id,
            "resourceId": graph_sp_id,
            "appRoleId": roles[permission]
        }
    )

    print(f"[+] Admin consent granted: {permission}")


# Generate client secret
expiry = datetime.now(timezone.utc) + timedelta(
    days=SECRET_VALIDITY_DAYS
)

secret = graph_request(
    "POST",
    f"applications/{object_id}/addPassword",
    json={
        "passwordCredential": {
            "displayName": "Backend Client Secret",
            "endDateTime": expiry.isoformat()
        }
    }
)

print("[+] Client secret generated")


# Print credentials
print("\n========== CREDENTIALS ==========\n")

print(json.dumps({
    "tenant_id": tenant_id,
    "client_id": client_id,
    "client_secret": secret["secretText"]
}, indent=4))

print("\n=================================")
print(f"Secret expires: {expiry.isoformat()}")