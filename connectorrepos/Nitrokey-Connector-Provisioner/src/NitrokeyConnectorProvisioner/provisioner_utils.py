from fido2.utils import websafe_decode, websafe_encode
from fido2.webauthn import PublicKeyCredentialCreationOptions
import copy

from NitrokeyConnectorProvisioner.odooapi import validate_token, list_orders, get_order, create_order

fidoFields = ["FidoRequest", "FidoResponse"]
device_types = ["NK3AM", "NK3AN", "NK3CN", "NKPK"]
device_names = ["Nitrokey 3A Mini", "Nitrokey 3A NFC", "Nitrokey 3C NFC", "Nitrokey Passkey"]

def transform_order_to_dict(order):
    order_dict={o["id"]: o for o in order}
    return order_dict

def transform_order_to_list(order):
    return list(order.values())

def get_pending_orders(token):
    orders = list_orders(token)
    pending_orders = []
    for order_id in orders:
        order = get_order(order_id, token)
        for device in order:
            if fidoFields[1] not in device:
                if order_id not in pending_orders:
                    pending_orders.append(order_id)
                    break
    return pending_orders

def update_order(order, id, val):
    order[id] = val

def validate_customer_token(token):
    return validate_token(token)

def get_full_order(order_id, token):
    full_order = get_order(order_id, token)
    return transform_order_to_dict(full_order)

def update_full_order(order_id, token, updated):
    full_order = get_full_order(order_id, token)
    for order in updated:
        full_order[order] = updated[order]
    full_order_list = transform_order_to_list(full_order)
    create_order(full_order_list, order_id, token)

#[{"userPrincipal": userPrincipal, "shippingAddress": shippingAddress, "device": device(NK3AN/ NK3AM/ NK3CN/ NKPK)}]}
def validate_order(orders):
    for order in orders:
        assert "id" in order, "Order ID not present"
        assert "userPrincipal" in order, "User principal not present"
        assert "shippingAddress" in order, "Shipping address not present"
        assert "device" in order, "Preferred device not present"
        assert order["device"] in device_types, "Invalid device type"
        assert fidoFields[0] in order, "FIDO Request not present"

def count_devices_id(order_id, token):
    order = get_order(order_id, token)
    return count_devices(order)

def count_devices(order): # Order as list
    devices = {d: 0 for d in device_types}
    order = get_pending(order)
    for o in order:
        device = o["device"]
        devices[device] +=1
    return devices

def get_pending(order): # Order as list
    pending = []
    for k in order:
        if isinstance(k, str):
            o = order[k]
        else:
            o = k
        if fidoFields[1] not in o:
            pending.append(o)
    return pending


def transform_request(fidoReq_temp):
    fidoReq = copy.deepcopy(fidoReq_temp)
    assert "publicKey" in fidoReq
    pubkey = fidoReq["publicKey"]
    pubkey["challenge"] = websafe_decode(pubkey["challenge"])
    pubkey["user"]["id"] = websafe_decode(pubkey["user"]["id"])
    if "excludeCredentials" in pubkey:
        pubkey.pop("excludeCredentials") # We are dealing with new NKs. Old credentials need not be handled
    return PublicKeyCredentialCreationOptions.from_dict(pubkey)

def transform_response(result, name):
    attestation_obj = result.response.attestation_object
    client_data = result.response.client_data
    cred_id = attestation_obj.auth_data.credential_data.credential_id if attestation_obj.auth_data.credential_data is not None else b""

    att = {
        "id": websafe_encode(cred_id),
        "response": {
            "clientDataJson": websafe_encode(client_data),
            "attestationObject": websafe_encode(attestation_obj),
        },
    }

    resp = {"displayName": name, "publicKeyCredential": att}
    return resp
