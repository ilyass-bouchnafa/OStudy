"""
src/ingestion/auth.py

One-time Google Drive authorization:

    python -m src.ingestion.auth

Opens a browser, asks for read access to Drive and write access limited to
the files this app creates (uploads), then saves credentials/token.json.
Run it on the host, not inside a container: the server only loads and
refreshes this token, it never starts the browser flow itself.
"""

import os
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

from src.ingestion.gdrive_loader import CREDENTIALS_FILE, LEGACY_TOKEN_FILE, SCOPES, TOKEN_FILE, save_token


def main() -> int:
    if not os.path.exists(CREDENTIALS_FILE):
        print(f"OAuth client secret not found: {CREDENTIALS_FILE}\n"
              "Create an OAuth client (desktop application) in the Google Cloud Console "
              "and save its JSON there.", file=sys.stderr)
        return 1

    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    creds = flow.run_local_server(port=0)

    # Le consentement Google est granulaire : l'utilisateur peut decocher
    # une permission. Sans lecture du Drive, le sync echouerait plus tard.
    granted = set(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    missing = [scope for scope in SCOPES if scope not in granted]
    if missing:
        print("Permission not granted: " + ", ".join(missing) +
              "\nRun the command again and keep every box checked.", file=sys.stderr)
        return 1

    save_token(creds)
    print(f"Google Drive authorized. Token saved to {TOKEN_FILE}")
    if os.path.exists(LEGACY_TOKEN_FILE):
        print(f"The old token is no longer used, you can delete it: {LEGACY_TOKEN_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
