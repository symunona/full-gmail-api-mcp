# Gmail MCP Server

Full Gmail API as a Claude Code MCP server. Multi-account. Filter management. Zero-inbox automation.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/symunona/full-gmail-api-mcp/main/install.sh | bash
```

Or locally: `bash install.sh`

## What you get

| Category | Tools |
|----------|-------|
| **Status** | `gmail_connector_status`, `gmail_list_accounts`, `gmail_get_profile` |
| **Filters** | `gmail_list_filters`, `gmail_create_filter`, `gmail_get_filter`, `gmail_delete_filter` |
| **Messages** | `gmail_list_messages`, `gmail_get_message`, `gmail_modify_message`, `gmail_batch_modify`, `gmail_batch_delete`, `gmail_trash_message`, `gmail_untrash_message`, `gmail_delete_message`, `gmail_mark_read`, `gmail_mark_unread`, `gmail_archive`, `gmail_star`, `gmail_mark_spam` |
| **Threads** | `gmail_search_threads`, `gmail_get_thread`, `gmail_thread_modify`, `gmail_thread_trash`, `gmail_thread_untrash`, `gmail_thread_delete` |
| **Send** | `gmail_send`, `gmail_reply` |
| **Drafts** | `gmail_list_drafts`, `gmail_get_draft`, `gmail_create_draft`, `gmail_send_draft`, `gmail_delete_draft` |
| **Labels** | `gmail_list_labels`, `gmail_get_label`, `gmail_create_label`, `gmail_update_label`, `gmail_delete_label` |
| **History** | `gmail_list_history` |
| **Settings** | `gmail_get_vacation`, `gmail_set_vacation`, `gmail_list_send_as`, `gmail_get_imap_settings`, `gmail_get_pop_settings`, `gmail_list_forwarding_addresses` |

## Multi-account

Every tool accepts an optional `account` parameter (email address). Omit to use the first configured account.

```
# Authorize additional accounts:
python setup_auth.py
```

## Token expiry

- **Access tokens**: expire hourly, auto-refreshed by the library
- **Refresh tokens**: never expire **if** your OAuth consent screen is published
  - Go to Google Console → APIs & Services → OAuth consent screen → **Publish App**
  - While in "Testing" mode: refresh tokens expire after 7 days
- **Revocation**: users can revoke at myaccount.google.com/permissions

## Service mode (optional)

Run as a persistent HTTP server instead of stdio:

```bash
# Start manually
python server.py --http --port 8765

# Or install as systemd user service (done by install.sh)
systemctl --user status gmail-mcp
```

Add to `.mcp.json` for HTTP mode:
```json
{ "mcpServers": { "gmail-full": { "url": "http://localhost:8765/mcp" } } }
```

## Check status

```bash
python server.py --status
```
