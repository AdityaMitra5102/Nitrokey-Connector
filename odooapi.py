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


def get_order(order_id, token):
    endpoint = f"{ENDPOINT_BASE}/{token}/{order_id}"
    resp = requests.get(endpoint)
    resp.raise_for_status()
    return resp.json()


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

