import nitrokey.nk3 as NK3
import nitrokey.nkpk as NKPK
from nitrokey.trussed.admin_app import Variant
from fido2.ctap2.base import Ctap2
from fido2.ctap2 import ClientPin, Config
from fido2.client import DefaultClientDataCollector, Fido2Client, UserInteraction
import secrets
import time

from NitrokeyConnectorProvisioner.provisioner_utils import fidoFields, transform_request, transform_response

nk3xn_types = ["NK3AN", "NK3CN"]

RP_ID = "login.microsoft.com"

PIN_LENGTH = 4
def generate_pin():
    temp_pin = "".join(secrets.choice("0123456789") for _ in range(PIN_LENGTH))
    return temp_pin

def get_pin_proto(info):
    for proto in ClientPin.PROTOCOLS:
        if proto.VERSION in info.pin_uv_protocols:
            return proto()
    return None

class UI_Callbacks:
    def status(self, s):
        pass

    def touch_start(self):
        pass

    def touch_end(self):
        pass

    def update(self):
        pass

class DevInteraction(UserInteraction):
    def __init__(self, pin, touch_callback = None):
        self.pin = pin
        self.touch_callback = touch_callback

    def prompt_up(self):
        if self.touch_callback:
            self.touch_callback()

    def request_pin(self, permissions, rd_id):
        return self.pin

    def request_uv(self, permissions, rd_id):
        return True

class Device:
    def __init__(self, dev, ui_callbacks = None):
        self.device = dev
        if ui_callbacks is None:
            ui_callbacks = UI_Callbacks()
        self.ui = ui_callbacks
        self.order = None
        self.uuid = str(dev.uuid())
        self.pin = None
        self.user_principal = ""
        self.shipping_address = ""
        self.fido_request = None
        self.fido_response = None
        self.is_errored = False
        self.is_complete = False
        if isinstance(dev, NKPK.NKPK):
            self.dev_type = "NKPK"
            self.dev_type_editable = False
        elif isinstance(dev, NK3.NK3):
            v = dev.admin.status().variant
            if v == Variant.NRF52:
                self.dev_type = "NK3AM"
                self.dev_type_editable = False
            else:
                self.dev_type = "NK3xN"
                self.dev_type_editable = True
                self.dev_type_edit_options = nk3xn_types
        else:
            self.is_errored = True

        self.name = f"{self.dev_type} {self.uuid[:5]}"
        self.ctap_hid = self.device.ctaphid_device()
        self.ctap2 = Ctap2(self.ctap_hid)
        info =  self.ctap2.info
        self.support_pin_expiry = info.options.get("authnrCfg", False)
        self.pin_protected = info.options.get("clientPin", False)
        self.is_locked = self.pin_protected
        self.is_force_change = info.options.get("force_pin_change", False)    
        self.ui.update()

    def set_ui(self, ui_ob):
        self.ui = ui_ob
        self.ui.update()

    def show_status(self, s):
        self.ui.status(f"<{self.name}>: {s}")

    def is_ready(self):
        if not self.order and self.ready_for_order(show=False):
            self.show_status("Waiting for order")
        return (not self.is_locked ) and (not self.dev_type_editable) and (not self.is_errored) and (not self.is_force_change) and (self.order is not None)

    def ready_for_order(self, show=True):
        if show:
            if self.dev_type_editable:
                self.show_status("Choose device type first")
            elif self.is_force_change:
                self.show_status("Device pin needs to be changed")
            elif self.is_locked:
                self.show_status("Device is locked with pin")
            elif self.is_errored:
                self.show_status("Device in error state")

        return (not self.is_locked ) and (not self.dev_type_editable) and (not self.is_errored) and (not self.is_force_change) and (self.order is None)

    def set_type(self, dev_type):
        assert self.dev_type_editable, "Device type cannot be changed"
        assert dev_type in nk3xn_types, "Invalid device type"
        self.dev_type = dev_type
        self.name = f"{self.dev_type} {self.uuid[:5]}"
        self.dev_type_editable = False
        self.ui.update()

    def validate_pin(self, pin):
        try:
            ClientPin(self.ctap2).get_pin_token(pin)
            self.pin = pin
            self.is_locked = False
            self.ui.update()
        except Exception as e:
            self.show_status(e)

    def assign_order(self, order):
        assert self.ready_for_order(), "Device not ready to receive order"
        assert order["device"] == self.dev_type, "Cannot be assigned to this device"
        self.order = order
        self.user_principal = order["userPrincipal"]
        self.shipping_address = order["shippingAddress"]
        self.fido_request = order[fidoFields[0]]
        self.ui.update()

    def update_order(self):
        if self.order and self.fido_response:
            self.order[fidoFields[1]] = self.fido_response
            if not self.pin_protected:
                self.order["PIN"] = self.pin
            self.order["UUID"] = self.uuid
            self.order["DispName"] = self.name

    def set_pin(self):
        client_pin = ClientPin(self.ctap2)
        client_pin.set_pin(self.pin)

    def expire_pin(self):
        pin_protocol = get_pin_proto(self.ctap2.info)
        permissions=ClientPin.PERMISSION.AUTHENTICATOR_CFG
        token = ClientPin(self.ctap2, pin_protocol).get_pin_token(self.pin, permissions)
        config = Config(self.ctap2, pin_protocol, token)
        config.set_min_pin_length(force_change_pin=True)

    def get_client(self):
        origin = f"https://{RP_ID}"
        client_data_collector = DefaultClientDataCollector(origin = origin)
        user_interaction = DevInteraction(pin = self.pin, touch_callback=self.ui.touch_start)
        client = Fido2Client(device = self.ctap_hid, client_data_collector = client_data_collector, user_interaction=user_interaction , extensions=[])
        return client

    def start_processing(self):
        assert self.is_ready(), "Device not ready"
        if not self.pin_protected:
            self.show_status("Device not pin protected. Assigning random pin")
            self.pin = generate_pin()
            self.set_pin()
            self.show_status("Pin assigned")
            time.sleep(1)

        client = self.get_client()
        self.show_status("Got FIDO2 Client")
        fido_req = transform_request(self.fido_request)
        self.show_status("Got FIDO2 Request")
        try:
            result = client.make_credential(fido_req)
        finally:
            self.ui.touch_end()
        self.show_status("FIDO2 Credential created")
        self.fido_response = transform_response(result, self.name)
        if (not self.pin_protected) and self.support_pin_expiry:
            self.expire_pin()
        self.is_complete = True

    def perform_provision(self):
        try:
            self.start_processing()
            self.update_order()
        except Exception as e:
            self.show_status(f"Error: {str(e)}")
            self.is_errored = True
        self.ui.update()