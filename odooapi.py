# Currently using Next cloud

import requests
import xml.etree.ElementTree as ET

ENDPOINT_BASE = "https://cloud.nitrokey.com/public.php/dav/files"
COMPLETE_MARKER = ".complete"


def create_order(order_list, order_id, token):
    endpoint = f"{ENDPOINT_BASE}/{token}/{order_id}"
    resp = requests.put(endpoint, json=order_list)
    resp.raise_for_status()
    return resp.ok


def _get_order_internal(order_id, token):
    endpoint = f"{ENDPOINT_BASE}/{token}/{order_id}"
    resp = requests.get(endpoint)
    resp.raise_for_status()
    return resp.json()


def get_order(order_id, token):
    try:
        return _get_order_internal(order_id, token)
    except Exception:
        return _get_order_internal(f"{order_id}{COMPLETE_MARKER}", token)


def validate_token(token):
    endpoint = f"{ENDPOINT_BASE}/{token}"
    resp = requests.get(endpoint)
    resp.raise_for_status()


def mark_complete(order_id, token):
    endpoint = f"{ENDPOINT_BASE}/{token}/{order_id}"
    resp = requests.request(
        method="MOVE",
        url=endpoint,
        headers={"Destination": f"{endpoint}{COMPLETE_MARKER}"},
    )
    resp.raise_for_status()


def list_orders(token):
    endpoint = f"{ENDPOINT_BASE}/{token}"
    resp = requests.request(method="PROPFIND", url=endpoint, headers={"Depth": "1"})
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    hrefs = [el.text for el in root.iter("{DAV:}href")]
    filter = f"{token}/"
    files = []
    for path in hrefs:
        if filter in path:
            file = path[path.index(filter) + len(filter) :]
            if file:
                files.append(file)
    return files


def list_pending_orders(token=None, orders=None):
    if orders is None:
        orders = list_orders(token)
    return [f for f in orders if not f.endswith(COMPLETE_MARKER)]


def list_completed_orders(token=None, orders=None):
    if orders is None:
        orders = list_orders(token)
    return [f[: -len(COMPLETE_MARKER)] for f in orders if f.endswith(COMPLETE_MARKER)]
