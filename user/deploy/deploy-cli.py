import sys
from pick import pick
from deploy import login, login_entra, deploy_connector, login_required_for_rollback, perform_rollback, init_credentials, enable_ui

### Utils
def enable_cli():
    global show, show_status, choose_menu, choose_bool
    show = show_cli
    show_status = show_status_cli
    choose_menu = choose_menu_cli
    choose_bool = choose_bool_cli
    enable_ui(show, show_status, choose_menu, choose_bool)

def show_cli(s):
    print(s)

def show_status_cli(s):
    print(s)

def choose_menu_cli(options, title):
    _, index = pick(options, title, indicator="=>", default_index=0)
    return index

def choose_bool_cli(title):
    _, index = pick(["Yes", "No"], title, indicator="=>")
    return index ==0

# CLI Logic
def deploy_connector_seperate_login():
    credential, subscription_id, subscription_client, suffix, azure_tenant = login()
    entra_credential, entra_tenant = login_entra()
    deploy_connector(subscription_client, suffix, credential, entra_credential, subscription_id, azure_tenant, entra_tenant)

def rollback():
    params = login_required_for_rollback()
    if params is None:
        credential, subscription_id, _, _, azure_tenant = login()
        entra_credential, entra_tenant = login_entra()
    else:
        credential, entra_credential, subscription_id, azure_tenant, entra_tenant = params
    perform_rollback(credential, entra_credential, subscription_id, azure_tenant, entra_tenant)

def main():
    init_credentials()
    enable_cli()
    if "--deploy" in sys.argv and "--rollback" in sys.argv:
        raise ValueError("Cannot deploy and rollback together")
    if "--deploy" not in sys.argv and "--rollback" not in sys.argv:
        show("Use --deploy or --rollback for deploying Nitrokey Connector or rolling back a failed process")
    if "--rollback" in sys.argv:
        rollback()
    if "--deploy" in sys.argv:
        try:
            deploy_connector_seperate_login()
        except Exception as e:
            show(f"Deployment failed: {e}")
            rollback_prompt = choose_bool("Nitrokey Connector deployment failed. Rollback?")
            if rollback_prompt:
                rollback()

if __name__ == '__main__':
    main()