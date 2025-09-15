import os

from msal import ConfidentialClientApplication


TENANT_ID = os.getenv("ENTRA_TENANT_ID")
CLIENT_ID = os.getenv("ENTRA_CLIENT_ID")
CLIENT_SECRET = os.getenv("ENTRA_CLIENT_SECRET")

OFFICE_CLIENT_ID = os.getenv("OFFICE_CLIENT_ID")
OFFICE_CLIENT_SECRET = os.getenv("OFFICE_CLIENT_SECRET")


msal_app = ConfidentialClientApplication(
    CLIENT_ID,
    authority=f"https://login.microsoftonline.com/{TENANT_ID}",
    client_credential=CLIENT_SECRET
)

office_msal_app = ConfidentialClientApplication(
    OFFICE_CLIENT_ID,
    authority=f"https://login.microsoftonline.com/{TENANT_ID}",
    client_credential=OFFICE_CLIENT_SECRET
)
