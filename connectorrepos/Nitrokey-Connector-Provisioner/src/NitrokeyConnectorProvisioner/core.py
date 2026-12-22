from collections import defaultdict, deque
import nitrokey.nk3 as NK3
import nitrokey.nkpk as NKPK
from nitrokey.trussed._connection import Transport


from NitrokeyConnectorProvisioner.device_manager import Device, UI_Callbacks
from NitrokeyConnectorProvisioner.provisioner_utils import validate_customer_token, count_devices_id, get_pending_orders, count_devices, update_order, get_full_order, update_full_order, device_types, device_names, get_pending

class Provisioner:
    def __init__(self, ui_callbacks = None):
        self.devices = []
        self.all_orders = None
        self.order_id = None
        self.orders = None
        self.customer_token = None
        self.ui_callbacks = UI_Callbacks()

    def get_devices(self):
       self.devices = []
       dev = []
       dev.extend(NK3.list(Transport.CTAPHID))
       dev.extend(NKPK.list())
       for d in dev:
           self.devices.append(Device(d))


    def get_customer(self, customer_token):
        self.customer_token = validate_customer_token(customer_token)
        self.all_orders = get_pending_orders(self.customer_token)

    def choose_order(self, order_id):
        self.order_id = order_id
        self.orders = get_full_order(self.order_id, self.customer_token)

    def get_devices_orders(self, order=None): 
        if order is None:
            order = self.get_pending_order()
        return count_devices(order)

    def get_devices_order_id(self, order_id = None):
        if order_id is None:
            order_id = self.order_id
        return count_devices_id(order_id, self.customer_token)


    def count_nk_devices(self):
        devices = {d: 0 for d in device_types}
        for d in self.devices:
            if d.dev_type in device_types:
                devices[d.dev_type] += 1
        return devices

    def ready_for_order_assignment(self):
        order_count = self.get_devices_orders()
        device_count = self.count_nk_devices()
        for d in order_count:
            if device_count[d] > order_count[d]:
                return False
        return True

    def get_pending_order(self):
        return get_pending(self.orders)

    def update_all_orders(self):
        for d in self.devices:
            if d.order is not None:
                update_order(self.orders, d.order["id"], d.order)
        update_full_order(self.order_id, self.customer_token, self.orders)

    def assign_orders(self):
        for d in self.devices:
            assert d.ready_for_order(), f"Device {d.name} not ready to assign order"

        assert self.ready_for_order_assignment(), "More devices present than orders. Please remove extra devices"

        pool = defaultdict(deque)
        for dev in self.devices:
            pool[dev.dev_type].append(dev)

        orders = self.get_pending_order()

        for order in orders:
            free = pool.get(order["device"])
            if free:
                free.popleft().assign_order(order)

    def device_name(self, code):
        if code in device_types:
            return device_names[device_types.index(code)]
        elif code == "NK3xN":
            return "Nitrokey 3"
        else:
            return "Unknown device"