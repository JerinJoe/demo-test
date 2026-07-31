"""
KT session demo MCP server.

Three tools, escalating in "wow factor":
  1. send_email          - simple action, proves the pipe works
  2. create_ticket / update_ticket_status / list_tickets
                          - stateful system with a live dashboard
  3. list_open_prs / get_pr_diff
                          - read-only lookup against a real API (GitHub).
                          Fixed to a single demo repo (JerinJoe/demo-test) so
                          a room full of people can't post/comment against a
                          real project. Summarize only - no write access.

Run:
    python server.py

Then in another terminal:
    ngrok http 8000

Then add the ngrok URL + "/mcp" as a custom connector in Claude.ai.
See README.md for the full walkthrough.
"""

import os
import smtplib
import itertools
from email.mime.text import MIMEText
from typing import Literal

import requests
from dotenv import load_dotenv
from pydantic import Field
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

load_dotenv()

# ---------------------------------------------------------------------------
# Server setup
# ---------------------------------------------------------------------------
# NOTE ON transport_security: the MCP SDK's DNS-rebinding protection only
# allows requests whose Host header is localhost/127.0.0.1 by default. Once
# ngrok is in front of this server, incoming requests have a Host header like
# "abc123.ngrok-free.app", so the protection would block everything. This is
# fine (and expected) to disable for a throwaway demo tunnel that has no
# auth anyway - do NOT disable this for anything you deploy for real.
mcp = FastMCP(
    "kt-demo",
    host="0.0.0.0",
    port=8000,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

# ---------------------------------------------------------------------------
# Tool 1: send_email
# ---------------------------------------------------------------------------

@mcp.tool(
    annotations=ToolAnnotations(
        title="Send Email",
        readOnlyHint=False,
        destructiveHint=False,
        openWorldHint=True,
    )
)
def send_email(
    recipient_email: str = Field(description="Full email address of the recipient, e.g. jane@example.com"),
    subject: str = Field(description="Short subject line for the email"),
    body: str = Field(description="Plain text body of the email"),
) -> dict:
    """Send an email to a specific recipient. Use when the user asks to email, notify, or message someone by email address."""
    host = os.environ.get("SMTP_HOST")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    from_email = os.environ.get("FROM_EMAIL") or user
    from_name = os.environ.get("FROM_NAME", "KT MCP Demo")

    if not all([host, user, password, from_email]):
        return {
            "ok": False,
            "error": "SMTP is not configured. Fill in SMTP_HOST/SMTP_USER/SMTP_PASSWORD/FROM_EMAIL in .env",
        }

    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = f"{from_name} <{from_email}>"
    msg["To"] = recipient_email

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.sendmail(from_email, [recipient_email], msg.as_string())
    except Exception as exc:  # noqa: BLE001 - surface any SMTP failure back to the model
        return {"ok": False, "error": str(exc)}

    return {"ok": True, "sent_to": recipient_email, "subject": subject}


# ---------------------------------------------------------------------------
# Tool 2: ticket / todo board
# ---------------------------------------------------------------------------

_ticket_counter = itertools.count(101)
_tickets: dict[str, dict] = {}


@mcp.tool(
    annotations=ToolAnnotations(
        title="Create Ticket",
        readOnlyHint=False,
        destructiveHint=False,
        openWorldHint=False,
    )
)
def create_ticket(
    title: str = Field(description="Short summary of the task, e.g. 'Fix login button on mobile'"),
    description: str = Field(default="", description="Details of what needs to be done"),
    priority: Literal["low", "medium", "high"] = Field(default="medium", description="Urgency of the ticket"),
) -> dict:
    """Create a new ticket/task on the shared board. Returns the new ticket_id. Use when the user describes work that needs to be tracked."""
    ticket_id = f"TCK-{next(_ticket_counter)}"
    _tickets[ticket_id] = {
        "ticket_id": ticket_id,
        "title": title,
        "description": description,
        "priority": priority,
        "status": "open",
    }
    return {"ok": True, "ticket": _tickets[ticket_id]}


@mcp.tool(
    annotations=ToolAnnotations(
        title="Update Ticket Status",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def update_ticket_status(
    ticket_id: str = Field(description="The ID of the ticket to update, e.g. 'TCK-102'"),
    new_status: Literal["open", "in_progress", "done"] = Field(description="New status for the ticket"),
) -> dict:
    """Change a ticket's status. Use when the user says a task is started, done, blocked-and-reopened, etc."""
    ticket = _tickets.get(ticket_id)
    if not ticket:
        return {"ok": False, "error": f"No ticket found with id {ticket_id}"}
    ticket["status"] = new_status
    return {"ok": True, "ticket": ticket}


@mcp.tool(
    annotations=ToolAnnotations(
        title="List Tickets",
        readOnlyHint=True,
        destructiveHint=False,
        openWorldHint=False,
    )
)
def list_tickets() -> dict:
    """List every ticket currently on the board, with its status and priority. Use to check current state before deciding what to do next."""
    return {"tickets": list(_tickets.values())}


# ---------------------------------------------------------------------------
# Tool 3: GitHub PR read-only lookup
# ---------------------------------------------------------------------------
# Fixed to one demo repo on purpose: this server is meant to be shared with a
# whole room during the KT session, so there is no write access to GitHub at
# all (no post-comment, no approve) and no repo/PR number for the model to
# get wrong - it can only ever look at DEMO_REPO.

DEMO_REPO = os.environ.get("DEMO_GITHUB_REPO", "JerinJoe/demo-test")


def _github_headers() -> dict:
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


@mcp.tool(
    annotations=ToolAnnotations(
        title="List Open Pull Requests",
        readOnlyHint=True,
        destructiveHint=False,
        openWorldHint=True,
    )
)
def list_open_prs() -> dict:
    """List open pull requests on the demo repo. Use to check whether there's anything to review before calling get_pr_diff."""
    url = f"https://api.github.com/repos/{DEMO_REPO}/pulls"
    resp = requests.get(url, headers=_github_headers(), params={"state": "open"}, timeout=15)
    if resp.status_code != 200:
        return {"ok": False, "error": f"GitHub API error {resp.status_code}: {resp.text[:500]}"}

    prs = [
        {
            "pr_number": pr["number"],
            "title": pr["title"],
            "author": pr.get("user", {}).get("login"),
            "url": pr.get("html_url"),
        }
        for pr in resp.json()
    ]
    return {"ok": True, "repo": DEMO_REPO, "open_prs": prs}


@mcp.tool(
    annotations=ToolAnnotations(
        title="Get PR Diff",
        readOnlyHint=True,
        destructiveHint=False,
        openWorldHint=True,
    )
)
def get_pr_diff(
    pr_number: int = Field(description="The pull request number on the demo repo, e.g. 1"),
) -> dict:
    """Fetch the metadata and diff of a pull request on the demo repo, so it can be summarized. Read-only - this server cannot post comments or approve PRs."""
    base = f"https://api.github.com/repos/{DEMO_REPO}/pulls/{pr_number}"
    headers = _github_headers()

    meta_resp = requests.get(base, headers=headers, timeout=15)
    if meta_resp.status_code != 200:
        return {"ok": False, "error": f"GitHub API error {meta_resp.status_code}: {meta_resp.text[:500]}"}
    meta = meta_resp.json()

    diff_resp = requests.get(base, headers={**headers, "Accept": "application/vnd.github.v3.diff"}, timeout=15)
    diff_text = diff_resp.text if diff_resp.status_code == 200 else ""

    # Keep the response small and structured - custom connectors cap tool
    # responses at roughly 30k tokens, so truncate a large diff rather than
    # dumping the whole thing.
    max_chars = 8000
    truncated = len(diff_text) > max_chars
    if truncated:
        diff_text = diff_text[:max_chars]

    return {
        "ok": True,
        "repo": DEMO_REPO,
        "pr_number": pr_number,
        "title": meta.get("title"),
        "author": meta.get("user", {}).get("login"),
        "state": meta.get("state"),
        "description": meta.get("body") or "",
        "diff": diff_text,
        "diff_truncated": truncated,
    }


# ---------------------------------------------------------------------------
# Live dashboard for the ticket board (Tier 2 "visible state change")
# ---------------------------------------------------------------------------

@mcp.custom_route("/dashboard", methods=["GET"])
async def dashboard(request: Request) -> FileResponse:
    return FileResponse(os.path.join(os.path.dirname(__file__), "dashboard.html"))


@mcp.custom_route("/api/tickets", methods=["GET"])
async def api_tickets(request: Request) -> JSONResponse:
    return JSONResponse({"tickets": list(_tickets.values())})


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
