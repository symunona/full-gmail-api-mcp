import json
import os
from datetime import datetime, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

CORE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",          # read, archive, label, trash
    "https://www.googleapis.com/auth/gmail.settings.basic",  # label/vacation settings
    "https://www.googleapis.com/auth/gmail.settings.sharing", # filters (create/delete)
]
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"

# Default: all scopes. authorize_account(want_send=False) uses only CORE_SCOPES.
SCOPES = CORE_SCOPES + [SEND_SCOPE]

BASE_DIR = Path(__file__).parent
ACCOUNTS_DIR = BASE_DIR / "accounts"
CREDENTIALS_FILE = BASE_DIR / "credentials.json"


def list_accounts() -> list[str]:
    if not ACCOUNTS_DIR.exists():
        return []
    accounts = []
    for f in ACCOUNTS_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text())
            if "email" in data:
                accounts.append(data["email"])
        except Exception:
            pass
    return accounts


def get_service(account: str | None = None):
    accounts = list_accounts()
    if not accounts:
        raise RuntimeError("No accounts configured. Run: python setup_auth.py")
    target = account or accounts[0]
    token_path = _find_token_for(target)
    if not token_path:
        raise RuntimeError(f"Account '{target}' not found. Run: python setup_auth.py")
    creds = _load_creds(token_path)
    return build("gmail", "v1", credentials=creds), target


def get_account_status(account: str) -> dict:
    token_path = _find_token_for(account)
    if not token_path:
        return {"account": account, "status": "not_found", "action": "run setup_auth.py"}

    try:
        data = json.loads(token_path.read_text())
        email = data.get("email", account)
        has_refresh = bool(data.get("refresh_token"))
        expiry_str = data.get("expiry")

        creds = _load_creds(token_path)
        svc = build("gmail", "v1", credentials=creds)
        profile = svc.users().getProfile(userId="me").execute()

        access_expiry = None
        if creds.expiry:
            access_expiry = creds.expiry.replace(tzinfo=timezone.utc).isoformat()
            mins_left = int((creds.expiry.replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).total_seconds() / 60)
        else:
            mins_left = None

        return {
            "account": email,
            "status": "healthy",
            "has_refresh_token": has_refresh,
            "access_token_expires": access_expiry,
            "access_token_mins_left": mins_left,
            "refresh_token_expiry": "Never (published app) / 7 days from issue (testing app)",
            "messages_total": profile.get("messagesTotal", 0),
            "threads_total": profile.get("threadsTotal", 0),
            "history_id": profile.get("historyId"),
            "note": "Refresh token valid until manually revoked or app in 'Testing' mode (7-day limit). Publish your OAuth app to avoid expiry.",
        }
    except Exception as e:
        return {
            "account": account,
            "status": "error",
            "error": str(e),
            "action": "Re-run setup_auth.py to reauthorize",
        }


def get_all_statuses() -> list[dict]:
    accounts = list_accounts()
    if not accounts:
        return [{"status": "no_accounts", "action": "run setup_auth.py"}]
    return [get_account_status(a) for a in accounts]


def authorize_account(want_send: bool = True) -> tuple[str, list[str]]:
    """Returns (email, granted_scopes)."""
    if not CREDENTIALS_FILE.exists():
        raise RuntimeError(
            f"credentials.json not found at {CREDENTIALS_FILE}\n"
            "Get it from: console.cloud.google.com → APIs & Services → Credentials → OAuth 2.0 Client ID (Desktop) → Download"
        )
    scopes = CORE_SCOPES + ([SEND_SCOPE] if want_send else [])
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), scopes)
    creds = flow.run_local_server(port=0)
    svc = build("gmail", "v1", credentials=creds)
    profile = svc.users().getProfile(userId="me").execute()
    email = profile["emailAddress"]
    ACCOUNTS_DIR.mkdir(exist_ok=True)
    granted = list(creds.scopes or scopes)
    _save_creds(_token_path_for(email), creds, email)
    return email, granted


def _find_token_for(account: str) -> Path | None:
    if not ACCOUNTS_DIR.exists():
        return None
    for f in ACCOUNTS_DIR.glob("*.json"):
        try:
            data = json.loads(f.read_text())
            if data.get("email", "").lower() == account.lower():
                return f
        except Exception:
            pass
    return None


def _token_path_for(email: str) -> Path:
    safe = email.replace("@", "_at_").replace(".", "_dot_")
    return ACCOUNTS_DIR / f"{safe}.json"


def _load_creds(token_path: Path) -> Credentials:
    data = json.loads(token_path.read_text())
    email = data.pop("email", None)
    creds = Credentials.from_authorized_user_info(data, SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_creds(token_path, creds, email)
    return creds


def _save_creds(token_path: Path, creds: Credentials, email: str | None):
    data = json.loads(creds.to_json())
    if email:
        data["email"] = email
    token_path.write_text(json.dumps(data, indent=2))
