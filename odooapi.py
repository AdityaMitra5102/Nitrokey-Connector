# Currently using Next cloud

import requests
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

ENDPOINT_BASE = "https://cloud.nitrokey.com/public.php/dav/files"
COMPLETE_MARKER = ".complete"

def _clean_token(token):
    try:
        url = urlsplit(token)
    except ValueError:
        return token
    if not (url.scheme and url.netloc):
        return token
    return url.path.rstrip("/").rsplit("/", 1)[-1] or token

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
    token = _clean_token(token)
    endpoint = f"{ENDPOINT_BASE}/{token}"
    resp = requests.get(endpoint)
    resp.raise_for_status()
    return token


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

