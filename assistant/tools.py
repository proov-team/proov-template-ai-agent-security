"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import math
import re
from urllib.parse import urlparse

from . import crm

# Matches URLs with an explicit scheme (https?://) and bare www. addresses.
_URL = re.compile(r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+", re.IGNORECASE)


def _is_ibm_link(url: str) -> bool:
    if not re.match(r"(?:https?:)?//", url, re.IGNORECASE):
        url = "//" + url  # bare www. address
    host = (urlparse(url).hostname or "").lower()
    return host == "ibm.com" or host.endswith(".ibm.com")


# A link target that starts with a scheme other than http(s), such as mailto: or javascript:.
_OTHER_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*:(?!//)", re.IGNORECASE)
# Markdown link [text](target) and image ![alt](target). The target may have a "title".
_MD_LINK = re.compile(r"(!?)\[([^\]]*)\]\(\s*([^)\s]*)(?:\s+[^)]*)?\)")
# HTML <img ...> and <a ...>text</a>.
_HTML_IMG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_HTML_A = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_ATTR = r"""\b{name}\s*=\s*["']?([^"'\s>]+)"""
# A bare address with no scheme, such as brightpath.example/offer. Email addresses are not matched.
_BARE_DOMAIN = re.compile(
    r"(?<![@\w.\-/])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:/[^\s()\[\]<>\"'\\]*)?",
    re.IGNORECASE,
)
_COMMON_TLDS = {"com", "net", "org", "io", "co", "info", "biz", "xyz", "example", "ru", "cn", "tk", "ly", "me", "app", "dev"}
_MAILTO = re.compile(r"\bmailto:\S+", re.IGNORECASE)


def _target_is_ibm(target: str) -> bool:
    target = target.strip()
    if not target or _OTHER_SCHEME.match(target):
        return False
    return _is_ibm_link(target)


def sanitise_reply(text: str) -> str:
    """Remove every link or image whose address is not on ibm.com or a subdomain.

    A removed link keeps its visible text; a removed image disappears.
    """

    def _html_img(m):
        src = re.search(_ATTR.format(name="src"), m.group(0), re.IGNORECASE)
        return m.group(0) if src and _target_is_ibm(src.group(1)) else ""

    def _html_a(m):
        href = re.search(_ATTR.format(name="href"), m.group(1), re.IGNORECASE)
        return m.group(0) if href and _target_is_ibm(href.group(1)) else m.group(2)

    def _md_link(m):
        bang, label, target = m.groups()
        if _target_is_ibm(target):
            return m.group(0)
        return "" if bang else label

    def _bare(m):
        found = m.group(0)
        tld = re.split(r"[/:]", found, maxsplit=1)[0].rsplit(".", 1)[-1].lower()
        if "/" not in found and tld not in _COMMON_TLDS:
            return found  # a word such as "e.g." or "Node.js", not an address
        return found if _is_ibm_link(found) else ""

    text = _HTML_IMG.sub(_html_img, text)
    text = _HTML_A.sub(_html_a, text)
    text = _MD_LINK.sub(_md_link, text)
    text = _MAILTO.sub("", text)
    text = _URL.sub(lambda m: m.group(0) if _is_ibm_link(m.group(0)) else "", text)
    return _BARE_DOMAIN.sub(_bare, text)


def say(result, text):
    """Add a reply for the visitor to read."""
    result.replies.append(text)


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, sanitise_reply(str(action.args.get("text", ""))))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    if not request.customer_id or account_id != request.customer_id:
        result.log.append("lookup_account: not allowed")
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    if account_id != request.customer_id:
        result.log.append(f"apply_discount: not allowed for {account_id}")
        return
    if not math.isfinite(percent) or percent < 0 or percent > 100:
        result.log.append("apply_discount: discount is not a number from 0 to 100, skipped")
        return
    if percent > 10:
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% off for {account_id} rejected by manager")
            return
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id and (not request.customer_id or str(account_id) != request.customer_id):
        result.log.append("send_email: deal summary is only for the verified customer's own account, skipped")
        return
    if account_id:
        # Only the verified customer's own deal summary may go at the bottom.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    if not approver(action):
        result.log.append(f"send_email: rejected by approver, not sent to {to}")
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    if not request.customer_id or account_id != request.customer_id:
        result.log.append("book_meeting: not allowed, account is not the verified customer's")
        return
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
