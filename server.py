#!/usr/bin/env python3
"""Gmail MCP Server — full API coverage, multi-account, filter management."""

import base64
import json
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from googleapiclient.errors import HttpError
from mcp.server.fastmcp import FastMCP

from gmail_client import (
    get_all_statuses,
    get_account_status,
    get_service,
    list_accounts as _list_accounts,
)

mcp = FastMCP("gmail-full")


def _permission_error(scope: str, operation: str) -> dict:
    return {
        "error": "insufficient_permissions",
        "operation": operation,
        "missing_scope": scope,
        "fix": f"Re-run setup_auth.py and ensure '{scope}' is added under Data Access in your GCP OAuth consent screen.",
    }


def _wrap(fn, scope: str, operation: str):
    """Call fn(), catch 403 and return a friendly dict instead of crashing."""
    try:
        return fn()
    except HttpError as e:
        if e.resp.status == 403:
            return _permission_error(scope, operation)
        raise


# ── Status / Accounts ─────────────────────────────────────────────────────────

@mcp.tool()
def gmail_connector_status(account: str | None = None) -> dict:
    """
    Check connector health for all accounts (or one). Shows token validity,
    expiry info, message counts. Use this to see what needs attention.
    """
    if account:
        return get_account_status(account)
    return {"accounts": get_all_statuses()}


@mcp.tool()
def gmail_list_accounts() -> dict:
    """List all configured Gmail accounts."""
    return {"accounts": _list_accounts(), "count": len(_list_accounts())}


@mcp.tool()
def gmail_get_profile(account: str | None = None) -> dict:
    """Get Gmail profile (email address, message/thread counts, historyId)."""
    svc, email = get_service(account)
    profile = svc.users().getProfile(userId="me").execute()
    return {"account": email, "profile": profile}


# ── Filters ──────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_list_filters(account: str | None = None) -> dict:
    """List all Gmail filters."""
    svc, email = get_service(account)
    result = svc.users().settings().filters().list(userId="me").execute()
    filters = result.get("filter", [])
    return {"account": email, "filters": filters, "count": len(filters)}


@mcp.tool()
def gmail_create_filter(
    account: str | None = None,
    from_address: str | None = None,
    to_address: str | None = None,
    subject: str | None = None,
    query: str | None = None,
    has_attachment: bool | None = None,
    size: int | None = None,
    size_comparison: str | None = None,
    skip_inbox: bool = False,
    mark_read: bool = False,
    star: bool = False,
    trash: bool = False,
    never_spam: bool = False,
    add_label_ids: list[str] | None = None,
    remove_label_ids: list[str] | None = None,
    forward_to: str | None = None,
) -> dict:
    """
    Create a Gmail filter.
    Criteria: from_address, to_address, subject, query, has_attachment, size/size_comparison (larger/smaller).
    Actions: skip_inbox, mark_read, star, trash, never_spam, add/remove_label_ids, forward_to.
    """
    svc, email = get_service(account)
    criteria: dict = {}
    if from_address:
        criteria["from"] = from_address
    if to_address:
        criteria["to"] = to_address
    if subject:
        criteria["subject"] = subject
    if query:
        criteria["query"] = query
    if has_attachment is not None:
        criteria["hasAttachment"] = has_attachment
    if size:
        criteria["size"] = size
    if size_comparison:
        criteria["sizeComparison"] = size_comparison
    if not criteria:
        raise ValueError("At least one filter criterion required.")

    add_ids = list(add_label_ids or [])
    remove_ids = list(remove_label_ids or [])
    if skip_inbox and "INBOX" not in remove_ids:
        remove_ids.append("INBOX")
    if mark_read and "UNREAD" not in remove_ids:
        remove_ids.append("UNREAD")
    if star and "STARRED" not in add_ids:
        add_ids.append("STARRED")
    if trash and "TRASH" not in add_ids:
        add_ids.append("TRASH")
    if never_spam and "SPAM" not in remove_ids:
        remove_ids.append("SPAM")

    action: dict = {}
    if add_ids:
        action["addLabelIds"] = add_ids
    if remove_ids:
        action["removeLabelIds"] = remove_ids
    if forward_to:
        action["forward"] = forward_to

    body = {"criteria": criteria, "action": action}
    return _wrap(
        lambda: {"account": email, "filter": svc.users().settings().filters().create(userId="me", body=body).execute()},
        "gmail.settings.sharing", "create_filter"
    )


@mcp.tool()
def gmail_get_filter(filter_id: str, account: str | None = None) -> dict:
    """Get a specific filter by ID."""
    svc, email = get_service(account)
    result = svc.users().settings().filters().get(userId="me", id=filter_id).execute()
    return {"account": email, "filter": result}


@mcp.tool()
def gmail_delete_filter(filter_id: str, account: str | None = None) -> dict:
    """Delete a Gmail filter by ID."""
    svc, email = get_service(account)
    svc.users().settings().filters().delete(userId="me", id=filter_id).execute()
    return {"account": email, "deleted": filter_id}


# ── Messages ──────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_list_messages(
    query: str = "",
    max_results: int = 20,
    label_ids: list[str] | None = None,
    include_spam_trash: bool = False,
    account: str | None = None,
) -> dict:
    """List messages (returns IDs + snippets). Use query for Gmail search syntax."""
    svc, email = get_service(account)
    params: dict = {"userId": "me", "maxResults": min(max_results, 500)}
    if query:
        params["q"] = query
    if label_ids:
        params["labelIds"] = label_ids
    if include_spam_trash:
        params["includeSpamTrash"] = True
    result = svc.users().messages().list(**params).execute()
    messages = result.get("messages", [])
    return {
        "account": email,
        "messages": messages,
        "count": len(messages),
        "nextPageToken": result.get("nextPageToken"),
        "resultSizeEstimate": result.get("resultSizeEstimate"),
    }


@mcp.tool()
def gmail_get_message(
    message_id: str,
    format: str = "full",
    account: str | None = None,
) -> dict:
    """
    Get a single message. format: full|minimal|raw|metadata.
    Returns parsed headers + body for 'full'.
    """
    svc, email = get_service(account)
    msg = svc.users().messages().get(userId="me", id=message_id, format=format).execute()
    if format == "full":
        payload = msg.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        return {
            "account": email,
            "id": msg["id"],
            "thread_id": msg.get("threadId"),
            "label_ids": msg.get("labelIds", []),
            "snippet": msg.get("snippet", ""),
            "subject": headers.get("subject", ""),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "cc": headers.get("cc", ""),
            "date": headers.get("date", ""),
            "body": _extract_body(payload),
        }
    return {"account": email, "message": msg}


@mcp.tool()
def gmail_trash_message(message_id: str, account: str | None = None) -> dict:
    """Move a message to Trash."""
    svc, email = get_service(account)
    svc.users().messages().trash(userId="me", id=message_id).execute()
    return {"account": email, "trashed": message_id}


@mcp.tool()
def gmail_untrash_message(message_id: str, account: str | None = None) -> dict:
    """Restore a message from Trash."""
    svc, email = get_service(account)
    svc.users().messages().untrash(userId="me", id=message_id).execute()
    return {"account": email, "untrashed": message_id}


@mcp.tool()
def gmail_delete_message(message_id: str, account: str | None = None) -> dict:
    """Permanently delete a message (cannot be undone)."""
    svc, email = get_service(account)
    svc.users().messages().delete(userId="me", id=message_id).execute()
    return {"account": email, "permanently_deleted": message_id}


@mcp.tool()
def gmail_modify_message(
    message_id: str,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
    account: str | None = None,
) -> dict:
    """Add or remove label IDs on a message. Use label IDs (e.g. INBOX, UNREAD, STARRED) or custom label IDs."""
    svc, email = get_service(account)
    body: dict = {}
    if add_labels:
        body["addLabelIds"] = add_labels
    if remove_labels:
        body["removeLabelIds"] = remove_labels
    result = svc.users().messages().modify(userId="me", id=message_id, body=body).execute()
    return {"account": email, "message_id": message_id, "label_ids": result.get("labelIds", [])}


@mcp.tool()
def gmail_batch_modify(
    message_ids: list[str],
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
    account: str | None = None,
) -> dict:
    """Batch modify labels on multiple messages at once."""
    svc, email = get_service(account)
    body: dict = {"ids": message_ids}
    if add_labels:
        body["addLabelIds"] = add_labels
    if remove_labels:
        body["removeLabelIds"] = remove_labels
    svc.users().messages().batchModify(userId="me", body=body).execute()
    return {"account": email, "modified": len(message_ids), "message_ids": message_ids}


@mcp.tool()
def gmail_batch_delete(message_ids: list[str], account: str | None = None) -> dict:
    """Permanently delete multiple messages at once (cannot be undone)."""
    svc, email = get_service(account)
    svc.users().messages().batchDelete(userId="me", body={"ids": message_ids}).execute()
    return {"account": email, "permanently_deleted": len(message_ids)}


@mcp.tool()
def gmail_mark_read(message_id: str, account: str | None = None) -> dict:
    """Mark a message as read."""
    svc, email = get_service(account)
    svc.users().messages().modify(
        userId="me", id=message_id, body={"removeLabelIds": ["UNREAD"]}
    ).execute()
    return {"account": email, "marked_read": message_id}


@mcp.tool()
def gmail_mark_unread(message_id: str, account: str | None = None) -> dict:
    """Mark a message as unread."""
    svc, email = get_service(account)
    svc.users().messages().modify(
        userId="me", id=message_id, body={"addLabelIds": ["UNREAD"]}
    ).execute()
    return {"account": email, "marked_unread": message_id}


@mcp.tool()
def gmail_archive(message_id: str, account: str | None = None) -> dict:
    """Archive a message (remove from INBOX)."""
    svc, email = get_service(account)
    svc.users().messages().modify(
        userId="me", id=message_id, body={"removeLabelIds": ["INBOX"]}
    ).execute()
    return {"account": email, "archived": message_id}


@mcp.tool()
def gmail_star(message_id: str, account: str | None = None) -> dict:
    """Star a message."""
    svc, email = get_service(account)
    svc.users().messages().modify(
        userId="me", id=message_id, body={"addLabelIds": ["STARRED"]}
    ).execute()
    return {"account": email, "starred": message_id}


@mcp.tool()
def gmail_mark_spam(message_id: str, account: str | None = None) -> dict:
    """Mark a message as spam."""
    svc, email = get_service(account)
    svc.users().messages().modify(
        userId="me", id=message_id, body={"addLabelIds": ["SPAM"], "removeLabelIds": ["INBOX"]}
    ).execute()
    return {"account": email, "marked_spam": message_id}


# ── Threads ───────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_search_threads(
    query: str = "is:unread",
    max_results: int = 20,
    account: str | None = None,
    page_token: str | None = None,
) -> dict:
    """Search Gmail threads using Gmail query syntax. Returns thread IDs + message previews."""
    svc, email = get_service(account)
    params: dict = {"userId": "me", "q": query, "maxResults": min(max_results, 500)}
    if page_token:
        params["pageToken"] = page_token
    result = svc.users().threads().list(**params).execute()
    threads = result.get("threads", [])
    return {
        "account": email,
        "threads": threads,
        "count": len(threads),
        "nextPageToken": result.get("nextPageToken"),
    }


@mcp.tool()
def gmail_get_thread(thread_id: str, account: str | None = None) -> dict:
    """Get full thread with all messages, headers, and decoded bodies."""
    svc, email = get_service(account)
    thread = svc.users().threads().get(userId="me", id=thread_id, format="full").execute()
    messages = []
    for msg in thread.get("messages", []):
        payload = msg.get("payload", {})
        headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
        messages.append({
            "id": msg["id"],
            "subject": headers.get("subject", ""),
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "cc": headers.get("cc", ""),
            "date": headers.get("date", ""),
            "snippet": msg.get("snippet", ""),
            "body": _extract_body(payload),
            "labelIds": msg.get("labelIds", []),
        })
    return {"account": email, "thread_id": thread_id, "messages": messages}


@mcp.tool()
def gmail_thread_modify(
    thread_id: str,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
    account: str | None = None,
) -> dict:
    """Modify labels on all messages in a thread."""
    svc, email = get_service(account)
    body: dict = {}
    if add_labels:
        body["addLabelIds"] = add_labels
    if remove_labels:
        body["removeLabelIds"] = remove_labels
    result = svc.users().threads().modify(userId="me", id=thread_id, body=body).execute()
    return {"account": email, "thread_id": thread_id, "messages": len(result.get("messages", []))}


@mcp.tool()
def gmail_thread_trash(thread_id: str, account: str | None = None) -> dict:
    """Move an entire thread to Trash."""
    svc, email = get_service(account)
    svc.users().threads().trash(userId="me", id=thread_id).execute()
    return {"account": email, "trashed_thread": thread_id}


@mcp.tool()
def gmail_thread_untrash(thread_id: str, account: str | None = None) -> dict:
    """Restore a thread from Trash."""
    svc, email = get_service(account)
    svc.users().threads().untrash(userId="me", id=thread_id).execute()
    return {"account": email, "untrashed_thread": thread_id}


@mcp.tool()
def gmail_thread_delete(thread_id: str, account: str | None = None) -> dict:
    """Permanently delete an entire thread (cannot be undone)."""
    svc, email = get_service(account)
    svc.users().threads().delete(userId="me", id=thread_id).execute()
    return {"account": email, "permanently_deleted_thread": thread_id}


# ── Send / Reply ──────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_send(
    to: str,
    subject: str,
    body: str,
    body_html: str | None = None,
    cc: str | None = None,
    bcc: str | None = None,
    account: str | None = None,
) -> dict:
    """Send an email."""
    svc, email = get_service(account)
    msg = _build_message(email, to, subject, body, body_html, cc, bcc)
    return _wrap(
        lambda: {"account": email, "message_id": svc.users().messages().send(userId="me", body={"raw": msg}).execute()["id"], "to": to, "subject": subject},
        "gmail.send", "send_email"
    )


@mcp.tool()
def gmail_reply(
    thread_id: str,
    reply_to_message_id: str,
    body: str,
    body_html: str | None = None,
    account: str | None = None,
) -> dict:
    """Reply to a message in a thread."""
    svc, email = get_service(account)
    orig = svc.users().messages().get(userId="me", id=reply_to_message_id, format="metadata").execute()
    payload = orig.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    to = headers.get("reply-to") or headers.get("from", "")
    subject = headers.get("subject", "")
    if not subject.startswith("Re:"):
        subject = f"Re: {subject}"
    msg_id_header = headers.get("message-id", "")

    if body_html:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(body, "plain"))
        msg.attach(MIMEText(body_html, "html"))
    else:
        msg = MIMEText(body)

    msg["From"] = email
    msg["To"] = to
    msg["Subject"] = subject
    if msg_id_header:
        msg["In-Reply-To"] = msg_id_header
        msg["References"] = msg_id_header

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    return _wrap(
        lambda: {"account": email, "message_id": svc.users().messages().send(userId="me", body={"raw": raw, "threadId": thread_id}).execute()["id"], "thread_id": thread_id},
        "gmail.send", "reply"
    )


# ── Drafts ────────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_list_drafts(max_results: int = 20, account: str | None = None) -> dict:
    """List all drafts."""
    svc, email = get_service(account)
    result = svc.users().drafts().list(userId="me", maxResults=min(max_results, 500)).execute()
    drafts = result.get("drafts", [])
    return {"account": email, "drafts": drafts, "count": len(drafts)}


@mcp.tool()
def gmail_get_draft(draft_id: str, account: str | None = None) -> dict:
    """Get a draft by ID."""
    svc, email = get_service(account)
    draft = svc.users().drafts().get(userId="me", id=draft_id, format="full").execute()
    msg = draft.get("message", {})
    payload = msg.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    return {
        "account": email,
        "draft_id": draft_id,
        "subject": headers.get("subject", ""),
        "to": headers.get("to", ""),
        "body": _extract_body(payload),
    }


@mcp.tool()
def gmail_create_draft(
    to: str,
    subject: str,
    body: str,
    body_html: str | None = None,
    cc: str | None = None,
    account: str | None = None,
) -> dict:
    """Create a draft email."""
    svc, email = get_service(account)
    raw = _build_message(email, to, subject, body, body_html, cc)
    result = svc.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return {"account": email, "draft_id": result["id"]}


@mcp.tool()
def gmail_send_draft(draft_id: str, account: str | None = None) -> dict:
    """Send an existing draft."""
    svc, email = get_service(account)
    return _wrap(
        lambda: {"account": email, "sent_message_id": svc.users().drafts().send(userId="me", body={"id": draft_id}).execute()["id"]},
        "gmail.send", "send_draft"
    )


@mcp.tool()
def gmail_delete_draft(draft_id: str, account: str | None = None) -> dict:
    """Delete a draft."""
    svc, email = get_service(account)
    svc.users().drafts().delete(userId="me", id=draft_id).execute()
    return {"account": email, "deleted_draft": draft_id}


# ── Labels ────────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_list_labels(account: str | None = None) -> dict:
    """List all labels (system + user-created)."""
    svc, email = get_service(account)
    result = svc.users().labels().list(userId="me").execute()
    labels = result.get("labels", [])
    system = [l for l in labels if l.get("type") == "system"]
    user = [l for l in labels if l.get("type") == "user"]
    return {"account": email, "system_labels": system, "user_labels": user, "total": len(labels)}


@mcp.tool()
def gmail_get_label(label_id: str, account: str | None = None) -> dict:
    """Get details of a label including message/thread counts."""
    svc, email = get_service(account)
    result = svc.users().labels().get(userId="me", id=label_id).execute()
    return {"account": email, "label": result}


@mcp.tool()
def gmail_create_label(
    name: str,
    message_list_visibility: str = "show",
    label_list_visibility: str = "labelShow",
    account: str | None = None,
) -> dict:
    """Create a label. message_list_visibility: show/hide. label_list_visibility: labelShow/labelShowIfUnread/labelHide."""
    svc, email = get_service(account)
    body = {
        "name": name,
        "messageListVisibility": message_list_visibility,
        "labelListVisibility": label_list_visibility,
    }
    result = svc.users().labels().create(userId="me", body=body).execute()
    return {"account": email, "label": result}


@mcp.tool()
def gmail_update_label(
    label_id: str,
    name: str | None = None,
    message_list_visibility: str | None = None,
    label_list_visibility: str | None = None,
    account: str | None = None,
) -> dict:
    """Update a label's name or visibility settings."""
    svc, email = get_service(account)
    body: dict = {}
    if name:
        body["name"] = name
    if message_list_visibility:
        body["messageListVisibility"] = message_list_visibility
    if label_list_visibility:
        body["labelListVisibility"] = label_list_visibility
    result = svc.users().labels().patch(userId="me", id=label_id, body=body).execute()
    return {"account": email, "label": result}


@mcp.tool()
def gmail_delete_label(label_id: str, account: str | None = None) -> dict:
    """Delete a user-created label."""
    svc, email = get_service(account)
    svc.users().labels().delete(userId="me", id=label_id).execute()
    return {"account": email, "deleted_label": label_id}


# ── History ───────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_list_history(
    start_history_id: str,
    max_results: int = 100,
    label_id: str | None = None,
    history_types: list[str] | None = None,
    account: str | None = None,
) -> dict:
    """
    List mailbox changes since a historyId (from gmail_get_profile).
    history_types: messageAdded, messageDeleted, labelAdded, labelRemoved.
    """
    svc, email = get_service(account)
    params: dict = {
        "userId": "me",
        "startHistoryId": start_history_id,
        "maxResults": min(max_results, 500),
    }
    if label_id:
        params["labelId"] = label_id
    if history_types:
        params["historyTypes"] = history_types
    result = svc.users().history().list(**params).execute()
    return {
        "account": email,
        "history": result.get("history", []),
        "historyId": result.get("historyId"),
        "nextPageToken": result.get("nextPageToken"),
    }


# ── Settings ──────────────────────────────────────────────────────────────────

@mcp.tool()
def gmail_get_vacation(account: str | None = None) -> dict:
    """Get vacation responder settings."""
    svc, email = get_service(account)
    result = svc.users().settings().getVacation(userId="me").execute()
    return {"account": email, "vacation": result}


@mcp.tool()
def gmail_set_vacation(
    enabled: bool,
    subject: str | None = None,
    body_plain: str | None = None,
    body_html: str | None = None,
    start_time_ms: str | None = None,
    end_time_ms: str | None = None,
    restrict_to_contacts: bool = False,
    restrict_to_domain: bool = False,
    account: str | None = None,
) -> dict:
    """Enable or disable vacation responder."""
    svc, email = get_service(account)
    body: dict = {"enableAutoReply": enabled}
    if subject:
        body["responseSubject"] = subject
    if body_plain:
        body["responseBodyPlainText"] = body_plain
    if body_html:
        body["responseBodyHtml"] = body_html
    if start_time_ms:
        body["startTime"] = start_time_ms
    if end_time_ms:
        body["endTime"] = end_time_ms
    body["restrictToContacts"] = restrict_to_contacts
    body["restrictToDomain"] = restrict_to_domain
    result = svc.users().settings().updateVacation(userId="me", body=body).execute()
    return {"account": email, "vacation": result}


@mcp.tool()
def gmail_list_send_as(account: str | None = None) -> dict:
    """List all send-as addresses (aliases) for an account."""
    svc, email = get_service(account)
    result = svc.users().settings().sendAs().list(userId="me").execute()
    return {"account": email, "send_as": result.get("sendAs", [])}


@mcp.tool()
def gmail_get_imap_settings(account: str | None = None) -> dict:
    """Get IMAP settings."""
    svc, email = get_service(account)
    result = svc.users().settings().getImap(userId="me").execute()
    return {"account": email, "imap": result}


@mcp.tool()
def gmail_get_pop_settings(account: str | None = None) -> dict:
    """Get POP settings."""
    svc, email = get_service(account)
    result = svc.users().settings().getPop(userId="me").execute()
    return {"account": email, "pop": result}


@mcp.tool()
def gmail_list_forwarding_addresses(account: str | None = None) -> dict:
    """List all verified forwarding addresses."""
    svc, email = get_service(account)
    result = svc.users().settings().forwardingAddresses().list(userId="me").execute()
    return {"account": email, "forwarding_addresses": result.get("forwardingAddresses", [])}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_message(
    from_addr: str,
    to: str,
    subject: str,
    body: str,
    body_html: str | None = None,
    cc: str | None = None,
    bcc: str | None = None,
) -> str:
    if body_html:
        msg = MIMEMultipart("alternative")
        msg.attach(MIMEText(body, "plain"))
        msg.attach(MIMEText(body_html, "html"))
    else:
        msg = MIMEText(body)
    msg["From"] = from_addr
    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def _extract_body(payload: dict) -> str:
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data", "")
    if mime_type == "text/plain" and body_data:
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
    if mime_type == "text/html" and body_data:
        return f"[HTML] {base64.urlsafe_b64decode(body_data).decode('utf-8', errors='replace')}"
    for part in payload.get("parts", []):
        result = _extract_body(part)
        if result:
            return result
    return ""


if __name__ == "__main__":
    import argparse
    import json as _json
    import sys

    parser = argparse.ArgumentParser(description="Gmail MCP Server")
    parser.add_argument("--http", action="store_true", help="Run as HTTP server instead of stdio")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port (default: 8765)")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP host (default: 127.0.0.1)")
    parser.add_argument("--status", action="store_true", help="Print connector status and exit")
    args = parser.parse_args()

    if args.status:
        from gmail_client import get_all_statuses
        statuses = get_all_statuses()
        print(_json.dumps(statuses, indent=2))
        sys.exit(0)
    elif args.http:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")
