#!/usr/bin/env python3
"""
Interactive Gmail OAuth setup wizard.
Walks through Google Cloud Console setup + account authorization step by step.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

# When called from a piped shell (curl | bash), stdin is the pipe, not the terminal.
# Reattach stdin to /dev/tty so input() works interactively.
if not sys.stdin.isatty():
    try:
        sys.stdin = open("/dev/tty", "r")
    except OSError:
        pass  # non-Linux or no tty — input() will fail gracefully

sys.path.insert(0, str(Path(__file__).parent))
from gmail_client import CREDENTIALS_FILE, SCOPES, ACCOUNTS_DIR, authorize_account, list_accounts, get_all_statuses

# ── Colors ────────────────────────────────────────────────────────────────────
R = "\033[0;31m"; G = "\033[0;32m"; Y = "\033[1;33m"
B = "\033[0;34m"; C = "\033[0;36m"; W = "\033[1;37m"; N = "\033[0m"

def info(msg):  print(f"{G}✓{N}  {msg}")
def step(n, msg): print(f"\n{W}[Step {n}]{N} {C}{msg}{N}")
def warn(msg):  print(f"{Y}⚠{N}  {msg}")
def err(msg):   print(f"{R}✗{N}  {msg}")
def hr():       print(f"\n{B}{'─' * 60}{N}")

def pause(msg="Press Enter to continue..."):
    input(f"\n{Y}→{N}  {msg}")

def ask_yes(msg) -> bool:
    ans = input(f"\n{Y}?{N}  {msg} [y/N] ").strip().lower()
    return ans in ("y", "yes")

def ask_skip(step_desc: str) -> bool:
    """Ask if user already completed this step and wants to skip it."""
    ans = input(f"\n{Y}?{N}  Already done — {step_desc}? Skip it? [y/N] ").strip().lower()
    return ans in ("y", "yes")

def open_url(url: str):
    """Open URL in default browser (Linux/Mac/WSL)."""
    openers = ["xdg-open", "open", "wslview"]
    for opener in openers:
        try:
            subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except FileNotFoundError:
            continue
    return False

def wait_for_file(path: Path, prompt: str) -> bool:
    """Poll for file to appear, showing a spinner."""
    print(f"\n{Y}Waiting for:{N} {path}")
    print(f"  {prompt}")
    for _ in range(180):  # wait up to 3 minutes
        if path.exists():
            return True
        sys.stdout.write(".")
        sys.stdout.flush()
        time.sleep(1)
    print()
    return False

# ── Main wizard ───────────────────────────────────────────────────────────────

def _show_accounts() -> list[dict]:
    statuses = get_all_statuses()
    print(f"\n  {W}Configured accounts:{N}")
    for i, s in enumerate(statuses, 1):
        color = G if s.get("status") == "healthy" else R
        msgs = s.get("messages_total", "")
        msgs_str = f"  ({msgs} messages)" if msgs else ""
        print(f"  {color}[{i}]{N} {W}{s.get('account')}{N} — {color}{s.get('status')}{N}{msgs_str}")
    return statuses


def _delete_account(statuses: list[dict]):
    if not statuses:
        warn("No accounts to delete.")
        return
    _show_accounts()
    raw = input(f"\n{Y}?{N}  Enter account number to delete (or Enter to cancel): ").strip()
    if not raw:
        return
    try:
        idx = int(raw) - 1
        account = statuses[idx]["account"]
    except (ValueError, IndexError):
        err("Invalid selection.")
        return
    if not ask_yes(f"Delete account {W}{account}{N}? This removes the local token only."):
        return
    from gmail_client import _find_token_for
    token_path = _find_token_for(account)
    if token_path and token_path.exists():
        token_path.unlink()
        info(f"Deleted token for {account}")
    else:
        warn(f"Token file not found for {account}")


def _reauth_account(statuses: list[dict]):
    if not statuses:
        warn("No accounts configured.")
        return
    _show_accounts()
    raw = input(f"\n{Y}?{N}  Enter account number to re-authorize (or Enter to cancel): ").strip()
    if not raw:
        return
    try:
        idx = int(raw) - 1
        account = statuses[idx]["account"]
    except (ValueError, IndexError):
        err("Invalid selection.")
        return
    # Remove old token so OAuth flow gets a fresh one
    from gmail_client import _find_token_for
    token_path = _find_token_for(account)
    if token_path and token_path.exists():
        token_path.unlink()
        info(f"Removed old token for {account}")
    info(f"Re-authorizing {account}...")
    _authorize_account()


def _detect_state() -> str:
    """Detect how far setup has progressed."""
    accounts = list_accounts()
    if accounts:
        return "accounts_exist"
    if CREDENTIALS_FILE.exists():
        return "creds_exist"
    return "fresh"


def main():
    hr()
    print(f"\n  {W}Gmail MCP Server — Auth Setup Wizard{N}")
    print(f"  Full Gmail API access for Claude Code\n")
    hr()

    state = _detect_state()

    # ── Fast-path: already have accounts ─────────────────────────────────────
    existing = list_accounts()
    if existing:
        statuses = _show_accounts()
        print(f"""
  {W}Options:{N}
    {C}[1]{N} Add new account
    {C}[2]{N} Delete an account
    {C}[3]{N} Re-authorize an account
    {C}[4]{N} Exit
""")
        choice = input(f"{Y}?{N}  Choose [1-4]: ").strip()
        if choice == "1":
            pass  # fall through to full setup or quick auth below
        elif choice == "2":
            _delete_account(statuses)
            sys.exit(0)
        elif choice == "3":
            _reauth_account(statuses)
            sys.exit(0)
        else:
            sys.exit(0)

        # Adding new account — skip Cloud Console setup if creds exist
        if CREDENTIALS_FILE.exists():
            info("credentials.json already present — skipping to account auth.")
            _authorize_account()
            return

    # ── Resume detection ──────────────────────────────────────────────────────
    if state == "creds_exist":
        info(f"credentials.json found — skipping Steps 1-4.")
        info("Jumping straight to account authorization.")
        _authorize_account()
        return

    # ── Explain the one-time app concept ─────────────────────────────────────
    print(f"""
  {W}Before we start — important concept:{N}

  Steps 1-4 create a {W}Google OAuth app{N} (your personal API client).
  You only do this {W}once{N}, no matter how many Gmail accounts you want to add.

  Think of it like:
    {C}credentials.json{N} = the app's identity (created once, shared by all accounts)
    {C}accounts/*.json{N}  = per-user tokens (one per Gmail address you authorize)

  So if you want to add bboborjan@gmail.com AND work@company.com,
  you create the app once (Steps 1-4), then authorize each account separately.

  {Y}Already have a credentials.json from a previous install?{N}
""")
    if ask_yes("Do you already have credentials.json from a previous setup?"):
        print(f"\n  Copy it to: {W}{CREDENTIALS_FILE}{N}\n")
        if not CREDENTIALS_FILE.exists():
            pause("Press Enter once the file is in place...")
        if CREDENTIALS_FILE.exists():
            info("credentials.json found — skipping to account authorization.")
            _authorize_account()
            return
        else:
            err(f"Still not found at {CREDENTIALS_FILE}")
            sys.exit(1)

    print(f"""
  {W}You are here:{N} Fresh setup — no credentials found yet.
  Steps: [1] GCP project → [2] Enable API → [3] Register app → [4] Download key → [5] Auth account

  {Y}Already partway through?{N} Answer 'y' to skip completed steps.
  {Y}Browser tip:{N} Use profile switcher (top-right avatar) to confirm correct Google account.
""")

    # ── Step 1: Google Cloud Project ─────────────────────────────────────────
    step(1, "Create a Google Cloud project")
    if ask_skip("you already have a GCP project"):
        info("Skipping Step 1.")
    else:
        print(f"""
  {W}Goal:{N} Google requires every API client to live inside a "project".
  Think of it as a namespace — it holds your API keys and settings.
  This is free and only needs to be done once.
""")
        url = "https://console.cloud.google.com/projectcreate"
        if open_url(url):
            info(f"Opened: {url}")
        else:
            print(f"  Open manually: {B}{url}{N}")

        print(f"""
  {W}What to do:{N}
    1. Enter a project name — e.g. {C}"gmail-mcp"{N}
    2. Click {W}CREATE{N}
    3. Wait ~10 seconds for it to be created
    4. Make sure it's selected in the top-left dropdown before continuing
""")
        pause("Project ready? Press Enter...")

    # ── Step 2: Enable Gmail API ──────────────────────────────────────────────
    step(2, "Enable the Gmail API")
    if ask_skip("Gmail API is already enabled in your project"):
        info("Skipping Step 2.")
    else:
        print(f"""
  {W}Goal:{N} By default, no APIs are active in a new project.
  We need to explicitly turn on the Gmail API so our app is allowed to use it.
""")
        url = "https://console.cloud.google.com/apis/library/gmail.googleapis.com"
        if open_url(url):
            info(f"Opened: {url}")
        else:
            print(f"  Open manually: {B}{url}{N}")

        print(f"""
  {W}What to do:{N}
    1. Confirm your project is selected in the top-left dropdown
    2. Click {W}ENABLE{N}
    3. Page reloads showing "Gmail API — Enabled"
""")
        pause("Gmail API enabled? Press Enter...")

    # ── Step 3: OAuth consent screen ─────────────────────────────────────────
    step(3, "Register your app (OAuth consent screen)")
    if ask_skip("you already configured and published the OAuth consent screen"):
        info("Skipping Step 3.")
    else:
        print(f"""
  {W}Goal:{N} We're creating a private OAuth app that the MCP server will
  use to access Gmail on your behalf. This is NOT a public app —
  it's just a way for Google to know "who is requesting access".
  You'll register the app name, what permissions it needs (Gmail scopes),
  and which Google accounts are allowed to use it.

  If Google redirected you to a new "Google Auth Platform" page,
  look for {W}Get started{N} or {W}Branding{N} in the left sidebar — same thing.
""")
        url = "https://console.cloud.google.com/apis/credentials/consent"
        if open_url(url):
            info(f"Opened: {url}")
        else:
            print(f"  Open manually: {B}{url}{N}")

        print(f"""
  {W}What to do (new Google Auth Platform UI — one multi-step page):{N}

    {W}① App Information{N}
      • App name: anything — e.g. {C}"mcp-email"{N} or {C}"my-mcp"{N}
        {Y}⚠  Do NOT use "Google" or "Gmail" in the name — Google blocks it{N}
      • User support email: your email
      • Click {W}Next{N}

    {W}② Audience{N}
      • Select {W}External{N}
        (Internal = Google Workspace orgs only; External = any Google account)
      • Click {W}Next{N}

    {W}③ Contact Information{N}
      • Developer contact email: your email
      • Click {W}Next{N}

    {W}④ Finish{N}
      • Click {W}Continue{N} or {W}Create{N}

    {W}⑤ Add Gmail scope (Data Access in left sidebar){N}
      • Click {W}Data Access{N} → {W}Add or remove scopes{N}
      • Search for "gmail", add: {C}https://mail.google.com/{N}
      • Click {W}Update{N} → {W}Save{N}

    {W}⑥ Publish the app (Audience in left sidebar){N}
      • Click {W}Audience{N} → find {W}Publish App{N} → confirm

  {Y}⚠  Step ⑥ is critical — skipping it means tokens expire in 7 days.{N}
  {Y}   Published = refresh tokens never expire.{N}
""")
        pause("App registered and published? Press Enter...")

    # ── Step 4: Create OAuth credentials ─────────────────────────────────────
    step(4, "Create the OAuth client key (credentials.json)")
    print(f"""
  {W}Goal:{N} Now we create the actual key-pair the MCP server uses to
  identify itself to Google. This is a client ID + secret, downloaded
  as a JSON file. It's like a password — keep it private, never commit it.
""")
    url = "https://console.cloud.google.com/apis/credentials/oauthclient"
    if open_url(url):
        info(f"Opened: {url}")
    else:
        print(f"  Open manually: {B}{url}{N}")
    print(f"""
  {W}What to do:{N}
    1. Application type: select {W}Desktop app{N}
       (Desktop = runs locally on your machine, which is exactly what this is)
    2. Name: anything — e.g. {C}"gmail-mcp-desktop"{N}
    3. Click {W}CREATE{N}
    4. A popup appears — click {W}DOWNLOAD JSON{N}
    5. Rename the downloaded file to {W}credentials.json{N}
    6. Move it to:

       {W}{CREDENTIALS_FILE}{N}

  Waiting for the file to appear there automatically...
""")

    # Poll for the file
    if not CREDENTIALS_FILE.exists():
        print(f"  {Y}Waiting for credentials.json to appear at:{N}")
        print(f"  {W}{CREDENTIALS_FILE}{N}\n")
        for i in range(180):
            if CREDENTIALS_FILE.exists():
                print()
                break
            sys.stdout.write(f"\r  {Y}⏳ Waiting... ({i+1}s){N}  ")
            sys.stdout.flush()
            time.sleep(1)
        else:
            print()
            err(f"credentials.json not found after 3 minutes.")
            print(f"\n  Save it manually to: {W}{CREDENTIALS_FILE}{N}")
            pause("Press Enter when credentials.json is in place...")

    if not CREDENTIALS_FILE.exists():
        err(f"credentials.json still not found at {CREDENTIALS_FILE}")
        sys.exit(1)

    info("credentials.json found!")

    # Validate it looks right
    try:
        data = json.loads(CREDENTIALS_FILE.read_text())
        client_type = list(data.keys())[0]  # "installed" or "web"
        client_id = data[client_type].get("client_id", "")[:20]
        info(f"Credentials type: {client_type}, client_id: {client_id}...")
        if client_type != "installed":
            warn("Expected 'Desktop app' credentials (type: installed). You may have downloaded 'Web' credentials.")
            warn("Go back and create Desktop app credentials.")
            if not ask_yes("Continue anyway?"):
                sys.exit(1)
    except Exception as e:
        warn(f"Could not parse credentials.json: {e}")

    # ── Step 5: Authorize Gmail account ──────────────────────────────────────
    _authorize_account()


def _authorize_account():
    step("→", "Authorize a Gmail account")
    print(f"""
  {W}Goal:{N} The MCP server now has an identity (the credentials.json).
  This step grants that identity access to a specific Gmail account.
  A browser window will open — sign in and click Allow.
  The resulting token is saved locally and used for all future API calls.
  You can repeat this for multiple accounts.
""")
    want_send = ask_yes(
        f"Grant {W}send email{N} permission for this account?\n"
        f"  {Y}No = read, search, filter, label, archive, trash all still work.{N}\n"
        f"  Only affects gmail_send / gmail_reply / gmail_send_draft tools."
    )
    if not want_send:
        print(f"\n  {Y}ℹ{N}  Send permission skipped — that's fine. You can re-auth later to add it.\n")

    pause("Ready? Press Enter to open the browser auth flow...")

    try:
        email, granted = authorize_account(want_send=want_send)
    except Exception as e:
        err(f"Authorization failed: {e}")
        sys.exit(1)

    hr()
    info(f"Account authorized: {W}{email}{N}")
    can_send = any("send" in s for s in granted)
    info(f"Send email: {'yes' if can_send else 'no (skipped — that is fine)'}")

    # Show status
    from gmail_client import get_account_status
    status = get_account_status(email)
    if status.get("status") == "healthy":
        info(f"Token is healthy")
        info(f"Refresh token present: {status.get('has_refresh_token')}")
        info(f"Messages in inbox: {status.get('messages_total', 'unknown')}")
        if not status.get("has_refresh_token"):
            warn("No refresh token! You may need to re-auth soon.")
            warn("Make sure your OAuth consent screen app is Published.")
    else:
        warn(f"Status check returned: {status}")

    print(f"\n  {G}✓  Setup complete for {W}{email}{G}!{N}")

    # Offer to add more
    print()
    all_accounts = list_accounts()
    info(f"All configured accounts: {', '.join(all_accounts)}")

    if ask_yes("Add another Gmail account?"):
        _authorize_account()
    else:
        hr()
        print(f"""
  {W}Next steps:{N}
  • Restart Claude Code to load the gmail-full MCP server
  • Check status anytime: {C}python {Path(__file__).parent}/server.py --status{N}
  • Re-auth an account: {C}python {Path(__file__).parent}/setup_auth.py{N}
""")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n\n{Y}Aborted.{N}")
        sys.exit(0)
