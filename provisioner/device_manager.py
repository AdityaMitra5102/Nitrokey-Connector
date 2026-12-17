import nitrokey.nk3 as NK3
import nitrokey.nkpk as NKPK
from nitrokey.trussed.admin_app import Variant
from fido2.ctap2.base import Ctap2
from fido2.ctap2 import ClientPin, Config

device_types = ["NK3AM", "NK3AN", "NK3CN", "NKPK"]
nk3xn_types = ["NK3AN", "NK3CN"]

class Device:
    def __init__(self, dev):
        self.device = dev
        self.is_ready = False
        self.uuid = str(dev.uuid())
        self.pin = None
        if isinstance(dev, NKPK.NKPK):
            self.dev_type = "NKPK"
            self.dev_type_editable = False
        else:
            v = dev.admin.status().variant
            if v == Variant.NRF52:
                self.dev_type = "NK3AM"
                self.dev_type_editable = False
            else:
                self.dev_type = "NK3xN"
                self.dev_type_editable = True
                self.dev_type_edit_options = nk3xn_types

        self.name = f"{self.dev_type} {self.uuid[:5]}"
        ctap_hid = self.device.ctaphid_device()
        self.ctap2 = Ctap2(ctap_hid)
        info =  self.ctap2.info
        self.support_pin_expiry = info.options.get("authnrCfg", False)
        self.pin_protected = info.options.get("clientPin", False)
        self.is_locked = self.pin_protected

    def set_type(self, dev_type):
        assert self.dev_type_editable, "Device type cannot be changed"
        assert dev_type in nk3xn_types, "Invalid device type"
        self.dev_type = dev_type
        self.name = f"{self.dev_type} {self.uuid[:5]}"
        self.dev_type_editable = False

    def validate_pin(self, pin):
        try:
            ClientPin(self.ctap2).get_pin_token(pin)
            self.pin = pin
            self.is_locked = False
        except Exception as e:
            print(e)