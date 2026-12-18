"""
Canonical Read-Only Gmail Intelligence Adapter for Operation JARVIS (Omega Sovereign v7.0).

Single unified contract across:
- Option B (Active workstation default): Existing dedicated Chrome profile via loopback 127.0.0.1:9222
  (%LOCALAPPDATA%\\OperationJARVIS\\ChromeProfile). Never extracts cookies/passwords/tokens.
- Option A (Ready drop-in): Official Gmail API (gmail.readonly scope) when credentials/token exist.
- Synthetic fixture mode (explicitly labeled source_mode="synthetic_fixture" for testing).

Strict read-only safety:
- Never sends, deletes, archives, labels, or unsubscribes.
- Treats ALL email content as untrusted data (prompt-injection quarantined).
- Clearly discloses when browser-based reading may affect read/unread state.
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from config.settings import settings
from core.working_context import working_context
from registry.browser_adapter import browser_adapter
from security.injection_guard import injection_guard

GMAIL_CREDENTIALS_FILE = Path(settings.task_db_path).parent.parent / "config" / "gmail_credentials.json"
GMAIL_TOKEN_FILE = Path(settings.task_db_path).parent / "gmail_token.json"

READ_ONLY_DISCLOSURE = (
    "Read-only intelligence mode: no emails are sent, deleted, archived, labeled, or modified. "
    "Note: opening an individual message inside the Chrome web UI may mark it read in Gmail."
)

# Categories requested by Sovereign v7.0
CATEGORY_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("account_security", ("security alert", "sign-in", "2-step", "password", "verification code", "otp", "suspicious", "access revoked", "appeal", "account disabled", "account suspended")),
    ("internship", ("internship", "intern ", "summer intern", "co-op", "stipend", "hiring", "application status", "shortlisted", "interview", "offer letter")),
    ("career", ("recruiter", "talent", "job opening", "role at", "career", "resume", "linkedin job", "apply now")),
    ("academic", ("university", "college", "assignment", "exam", "semester", "professor", "syllabus", "lab submission", "grade", "faculty", "course", "deadline")),
    ("financial", ("invoice", "receipt", "payment", "transaction", "statement", "bank", "upi", "order confirmed", "refund", "billing", "subscription charged")),
    ("promotional", ("unsubscribe", "% off", "sale", "deal", "promo", "offer ends", "limited time", "newsletter", "digest", "shop now", "discount")),
    ("notifications", ("noreply", "no-reply", "donotreply", "notification", "commented on", "liked your", "mentioned you", "new follower", "weekly update", "automated message")),
]

DEADLINE_RE = re.compile(
    r"\b(?:due|deadline|submit\s+by|before|by|expires?\s+on|last\s+date)\s*[:\-]?\s*"
    r"((?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"\d{1,2}[\/\-]\d{1,2}(?:[\/\-]\d{2,4})?|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:,?\s*\d{4})?))",
    re.IGNORECASE,
)

ACTION_VERB_RE = re.compile(
    r"\b(?:please\s+(?:reply|respond|submit|confirm|send|upload|complete|review|verify|update)|"
    r"action\s+required|response\s+needed|let\s+us\s+know|rsvp|kindly\s+provide)\b",
    re.IGNORECASE,
)

PROMO_SENDER_RE = re.compile(r"\b(?:newsletter|promo|marketing|deals|offers|updates|recommendations)\b", re.IGNORECASE)
AUTOMATED_SENDER_RE = re.compile(r"\b(?:no[-_.]?reply|noreply|donotreply|notifications?|alerts?|mailer[-_.]?daemon|automated|bounce)\b", re.IGNORECASE)


def _sanitize_query_token(value: str) -> str:
    """Strips dangerous characters while preserving email addresses and safe search terms."""
    cleaned = re.sub(r"[\r\n\x00`$;|&]", " ", str(value or "")).strip()
    return re.sub(r"\s+", " ", cleaned)


def build_gmail_query(
    keywords: Optional[str] = None,
    sender: Optional[str] = None,
    senders: Optional[List[str]] = None,
    recipient: Optional[str] = None,
    subject: Optional[str] = None,
    after: Optional[str] = None,
    before: Optional[str] = None,
    newer_than: Optional[str] = None,
    unread_only: bool = False,
    inbox_only: bool = False,
    has_attachment: bool = False,
    include_spam_trash: bool = False,
) -> str:
    """Builds a safe Gmail search query string from structured parameters."""
    parts: List[str] = []
    if inbox_only:
        parts.append("in:inbox")
    if unread_only:
        parts.append("is:unread")
    if has_attachment:
        parts.append("has:attachment")

    sender_list: List[str] = []
    if sender:
        sender_list.append(_sanitize_query_token(sender))
    if senders:
        for s in senders:
            st = _sanitize_query_token(s)
            if st and st not in sender_list:
                sender_list.append(st)
    if len(sender_list) == 1:
        parts.append(f"from:{sender_list[0]}")
    elif len(sender_list) > 1:
        joined = " ".join(f"from:{s}" for s in sender_list)
        parts.append("{" + joined + "}")

    if recipient:
        parts.append(f"to:{_sanitize_query_token(recipient)}")
    if subject:
        s_tok = _sanitize_query_token(subject)
        parts.append(f'subject:"{s_tok}"' if " " in s_tok else f"subject:{s_tok}")
    if newer_than and re.match(r"^\d+[dmy]$", str(newer_than).strip().lower()):
        parts.append(f"newer_than:{str(newer_than).strip().lower()}")
    if after and re.match(r"^\d{4}[\/\-]\d{2}[\/\-]\d{2}$", str(after).strip()):
        parts.append(f"after:{str(after).strip().replace('-', '/')}")
    if before and re.match(r"^\d{4}[\/\-]\d{2}[\/\-]\d{2}$", str(before).strip()):
        parts.append(f"before:{str(before).strip().replace('-', '/')}")
    if keywords:
        kw = _sanitize_query_token(keywords)
        if kw:
            parts.append(kw)
    if not include_spam_trash:
        parts.append("-in:spam -in:trash")
    return " ".join(parts).strip()


def _extract_email_addr(raw_sender: str) -> str:
    if not raw_sender:
        return ""
    m = re.search(r"<([^>]+@[^>]+)>", raw_sender)
    if m:
        return m.group(1).strip().lower()
    m2 = re.search(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", raw_sender)
    return m2.group(0).strip().lower() if m2 else ""


def _quarantine_untrusted(text: str) -> Tuple[str, bool]:
    """Detects indirect prompt injection inside email body/subject without executing anything."""
    raw = str(text or "")
    flagged = bool(injection_guard.scan_for_injection(raw))
    return raw, flagged


def _normalize_message(msg: Dict[str, Any], source_mode: str = "live_gmail_chrome") -> Dict[str, Any]:
    sender = str(msg.get("sender") or msg.get("from") or "").strip()
    sender_email = str(msg.get("sender_email") or _extract_email_addr(sender)).strip().lower()
    subject, inj_subj = _quarantine_untrusted(str(msg.get("subject") or "(no subject)"))
    body, inj_body = _quarantine_untrusted(str(msg.get("body") or msg.get("snippet") or ""))
    snippet = str(msg.get("snippet") or body[:220]).strip()
    return {
        "id": str(msg.get("id") or msg.get("message_id") or ""),
        "thread_id": str(msg.get("thread_id") or msg.get("id") or ""),
        "sender": sender,
        "sender_email": sender_email,
        "subject": subject,
        "date": str(msg.get("date") or msg.get("received_at") or ""),
        "is_read": bool(msg.get("is_read", True)),
        "is_sent": bool(msg.get("is_sent", False)),
        "has_attachments": bool(msg.get("has_attachments", False)),
        "in_reply_to": msg.get("in_reply_to"),
        "labels": list(msg.get("labels") or []),
        "snippet": snippet,
        "body": body,
        "url": str(msg.get("url") or msg.get("link") or ""),
        "untrusted_data": True,
        "prompt_injection_detected": bool(inj_subj or inj_body),
        "source_mode": msg.get("source_mode") or source_mode,
    }


def classify_message(msg: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only deterministic classification into Sovereign v7.0 categories + action/deadline signals."""
    norm = _normalize_message(msg, source_mode=msg.get("source_mode", "unknown"))
    hay = f"{norm['sender']} {norm['sender_email']} {norm['subject']} {norm['snippet']} {norm['body'][:800]}".lower()

    matched_cats: List[str] = []
    for cat, kws in CATEGORY_RULES:
        if any(k in hay for k in kws):
            matched_cats.append(cat)

    # Reply / action / deadline extraction
    deadlines = [m.group(1).strip() for m in DEADLINE_RE.finditer(f"{norm['subject']} {norm['body'][:1200]}")]
    action_needed = bool(ACTION_VERB_RE.search(f"{norm['subject']} {norm['body'][:1200]}")) or bool(deadlines)
    reply_requested = bool(re.search(r"\b(?:please\s+(?:reply|respond|get\s+back|let\s+(?:me|us)\s+know)|can\s+you\s+confirm|waiting\s+for\s+your\s+response)\b", hay))

    if "account_security" in matched_cats and any(w in hay for w in ("appeal", "disabled", "suspended", "unauthorized", "breach")):
        primary = "urgent"
    elif action_needed and ("internship" in matched_cats or "academic" in matched_cats):
        primary = "requires_action"
    elif matched_cats:
        primary = matched_cats[0]
    elif action_needed:
        primary = "requires_action"
    else:
        primary = "informational"

    importance = "high" if primary in ("urgent", "requires_action", "account_security", "internship") or deadlines else (
        "low" if primary in ("promotional", "notifications") else "normal"
    )
    if norm["prompt_injection_detected"]:
        importance = "high"

    return {
        "id": norm["id"],
        "thread_id": norm["thread_id"],
        "sender": norm["sender"],
        "sender_email": norm["sender_email"],
        "subject": norm["subject"],
        "date": norm["date"],
        "is_read": norm["is_read"],
        "primary_category": primary,
        "tags": matched_cats or [primary],
        "importance": importance,
        "action_required": action_needed,
        "reply_requested": reply_requested,
        "deadlines": list(dict.fromkeys(deadlines))[:5],
        "prompt_injection_detected": norm["prompt_injection_detected"],
        "untrusted_data": True,
        "source_mode": norm["source_mode"],
        "snippet": norm["snippet"][:200],
    }


def classify_reply_type(
    target_org_or_sender: str,
    messages: List[Dict[str, Any]],
    case_keywords: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Distinguishes real replies from automated notifications, acknowledgments, support-case updates,
    and unrelated promotional emails. Never trusts display name alone when email address is available.
    """
    target = (target_org_or_sender or "").strip().lower()
    target_domain = target.split("@", 1)[-1] if "@" in target else target
    kw_list = [k.lower() for k in (case_keywords or []) if k.strip()]

    related_incoming: List[Dict[str, Any]] = []
    related_outgoing: List[Dict[str, Any]] = []
    outgoing_threads: set = set()

    for raw in messages:
        m = _normalize_message(raw, source_mode=raw.get("source_mode", "unknown"))
        se = m["sender_email"]
        subj_body = f"{m['subject']} {m['snippet']} {m['body'][:1000]}".lower()
        sender_match = bool(
            (target_domain and target_domain in se)
            or (target and target in se)
            or (not se and target and target in m["sender"].lower())
        )
        content_match = bool(target and target in subj_body)
        if not (sender_match or content_match):
            continue
        if m["is_sent"]:
            related_outgoing.append(m)
            if m["thread_id"]:
                outgoing_threads.add(m["thread_id"])
        else:
            related_incoming.append(m)

    if not related_incoming:
        return {
            "ok": True,
            "target": target_org_or_sender,
            "has_reply": False,
            "has_any_message": False,
            "classification": "NO_REPLY_FOUND",
            "latest_message": None,
            "related_count": 0,
            "summary": f"No incoming messages matching '{target_org_or_sender}' were found in the inspected scope.",
            "caveat": "A limited search returning zero results does not prove no email exists outside the searched folder/date range.",
        }

    # Score each incoming message for reply vs automated notification vs promo
    scored: List[Tuple[int, str, str, Dict[str, Any]]] = []
    for m in related_incoming:
        se = m["sender_email"]
        subj_l = m["subject"].lower()
        body_l = f"{m['snippet']} {m['body'][:1200]}".lower()
        full_l = f"{subj_l} {body_l}"

        is_in_outgoing_thread = bool(m["thread_id"] and m["thread_id"] in outgoing_threads)
        has_re = bool(re.match(r"^\s*re\s*:", subj_l)) or bool(m.get("in_reply_to"))
        is_promo = bool(PROMO_SENDER_RE.search(se) or any(p in full_l for p in ("unsubscribe", "% off", "job alert", "jobs for you", "people you may know", "top picks")))
        is_auto = bool(AUTOMATED_SENDER_RE.search(se))
        is_ack = bool(any(p in full_l for p in ("we received your request", "we have received your", "auto-reply", "automated confirmation", "ticket has been created", "case number received")))
        is_support = bool(any(p in full_l for p in ("appeal", "case #", "case id", "support case", "ticket #", "review decision", "restored", "violation", "account review", "decision on your")))
        kw_hit = bool(kw_list and any(k in full_l for k in kw_list))
        verified_domain = bool(target_domain and target_domain in se) if se else False

        if is_promo and not kw_hit and not is_in_outgoing_thread:
            cls, score = "PROMOTIONAL", 10
        elif (is_in_outgoing_thread or has_re) and not is_auto and not is_ack and verified_domain:
            cls, score = "HUMAN_REPLY", 100
        elif is_support and (verified_domain or kw_hit):
            cls, score = "SUPPORT_CASE_UPDATE", 85
        elif is_ack:
            cls, score = "ACKNOWLEDGMENT", 50
        elif is_auto:
            cls, score = "AUTOMATED_NOTIFICATION", 25
        elif kw_hit and verified_domain:
            cls, score = "PLAUSIBLE_REPLY", 70
        elif not se:
            cls, score = "INSUFFICIENT_EVIDENCE", 30
        else:
            cls, score = "UNRELATED_OR_GENERAL_MESSAGE", 20

        reason = (
            f"sender_domain_match={verified_domain}, in_outgoing_thread={is_in_outgoing_thread}, "
            f"has_re_header={has_re}, automated_sender={is_auto}, promo_signal={is_promo}"
        )
        scored.append((score, cls, reason, m))

    scored.sort(key=lambda x: (x[0], x[3].get("date", "")), reverse=True)
    top_score, top_cls, top_reason, top_msg = scored[0]
    has_reply = top_cls in ("HUMAN_REPLY", "SUPPORT_CASE_UPDATE", "PLAUSIBLE_REPLY")

    return {
        "ok": True,
        "target": target_org_or_sender,
        "has_reply": has_reply,
        "has_any_message": True,
        "classification": top_cls,
        "confidence_note": top_reason,
        "latest_message": {
            "id": top_msg["id"],
            "thread_id": top_msg["thread_id"],
            "sender": top_msg["sender"],
            "sender_email": top_msg["sender_email"],
            "subject": top_msg["subject"],
            "date": top_msg["date"],
            "snippet": top_msg["snippet"][:300],
            "url": top_msg["url"],
            "prompt_injection_detected": top_msg["prompt_injection_detected"],
            "source_mode": top_msg["source_mode"],
        },
        "related_count": len(related_incoming),
        "outgoing_correlated": len(related_outgoing),
        "all_candidates": [
            {"id": m["id"], "subject": m["subject"], "date": m["date"], "classification": c, "sender_email": m["sender_email"]}
            for _, c, _, m in scored[:8]
        ],
        "summary": (
            f"{target_org_or_sender}: {top_cls}. Latest: '{top_msg['subject']}' from {top_msg['sender']} on {top_msg['date']}."
        ),
    }


class GmailAdapter:
    """Canonical read-only Gmail intelligence interface."""

    def gmail_status(self) -> Dict[str, Any]:
        """Reports actual Gmail retrieval backend readiness (never claims auth without verifying)."""
        has_api_creds = GMAIL_CREDENTIALS_FILE.is_file()
        has_api_token = GMAIL_TOKEN_FILE.is_file()
        profile_dir = Path(str(settings.jarvis_chrome_profile))
        profile_exists = profile_dir.exists()
        cdp_port = int(settings.chrome_debugging_port)
        cdp_open = browser_adapter.is_port_open(cdp_port)
        cdp_tabs = browser_adapter.get_cdp_tabs(cdp_port) if cdp_open else []
        gmail_tab = next((t for t in cdp_tabs if t.get("type") == "page" and "mail.google.com" in (t.get("url") or "")), None)

        active_mode = "gmail_api" if (has_api_creds and has_api_token) else ("chrome_cdp" if cdp_open else "chrome_profile_ready")
        return {
            "ok": True,
            "active_mode": active_mode,
            "gmail_api_credentials_present": has_api_creds,
            "gmail_api_token_present": has_api_token,
            "chrome_profile_path": str(profile_dir),
            "chrome_profile_exists": profile_exists,
            "cdp_port": cdp_port,
            "cdp_open": cdp_open,
            "gmail_tab_open": gmail_tab is not None,
            "gmail_tab_title": gmail_tab.get("title") if gmail_tab else None,
            "read_only_disclosure": READ_ONLY_DISCLOSURE,
        }

    def open_gmail(self) -> Dict[str, Any]:
        """Opens Gmail in the dedicated authorized JARVIS Chrome profile (Option B)."""
        launch = browser_adapter.ensure_jarvis_chrome()
        if not launch.get("ok"):
            return {"ok": False, "status": "BLOCKED", "error": launch.get("error", "Could not start JARVIS Chrome.")}
        return {
            "ok": True,
            "status": "VERIFIED",
            "mode": "chrome_cdp",
            "port": launch.get("port"),
            "profile_dir": launch.get("profile_dir"),
            "reused": launch.get("reused"),
            "message": "Opened Gmail in dedicated authorized JARVIS Chrome profile.",
            "read_only_disclosure": READ_ONLY_DISCLOSURE,
        }

    def _fetch_via_chrome_cdp(self, query: str = "", limit: int = 10) -> Dict[str, Any]:
        """Read-only Gmail retrieval via existing dedicated Chrome profile on loopback 127.0.0.1:9222."""
        cdp_port = int(settings.chrome_debugging_port)
        if not browser_adapter.is_port_open(cdp_port):
            launch = browser_adapter.ensure_jarvis_chrome()
            if not launch.get("ok"):
                return {
                    "ok": False,
                    "status": "BLOCKED",
                    "authenticated": False,
                    "source_mode": "live_gmail_chrome",
                    "error": launch.get("error", "Dedicated JARVIS Chrome is not reachable on loopback 9222."),
                    "query": query,
                    "messages": [],
                }

        target_url = f"https://mail.google.com/mail/u/0/#search/{quote(query)}" if query else "https://mail.google.com/mail/u/0/#inbox"
        cmd = ["npx", "-y", "@playwright/mcp@latest", "--cdp-endpoint", f"http://127.0.0.1:{cdp_port}"]
        calls = [
            {"name": "browser_navigate", "arguments": {"url": target_url}, "timeout": 18.0},
            {"name": "browser_snapshot", "arguments": {}, "timeout": 12.0},
        ]
        res = browser_adapter._execute_mcp_session(cmd, calls, timeout=35.0)
        snap_res = res[-1] if res else {}
        if not snap_res.get("ok"):
            return {
                "ok": False,
                "status": "INDETERMINATE",
                "authenticated": False,
                "source_mode": "live_gmail_chrome",
                "error": snap_res.get("error", "Failed to capture Gmail snapshot."),
                "query": query,
                "messages": [],
            }
        snap = snap_res.get("content", "")
        is_signin = any(s in snap for s in ("Sign in - Google Accounts", "accounts.google.com/signin", "accounts.google.com/v3/signin"))
        if is_signin:
            return {
                "ok": False,
                "status": "AUTHENTICATION_REQUIRED",
                "authenticated": False,
                "source_mode": "live_gmail_chrome",
                "error": "Google Account sign-in is required in the dedicated JARVIS Chrome profile. Automated tools never inject passwords or bypass MFA/CAPTCHA.",
                "query": query,
                "messages": [],
                "action_required": "Complete Google Sign-In once in the opened JARVIS Chrome window (%LOCALAPPDATA%\\OperationJARVIS\\ChromeProfile).",
            }
        parsed = browser_adapter._parse_gmail_snapshot(snap, target_date="", limit=limit)
        normed = [_normalize_message(m, source_mode="live_gmail_chrome") for m in parsed]
        return {
            "ok": True,
            "status": "VERIFIED",
            "authenticated": True,
            "source_mode": "live_gmail_chrome",
            "query": query,
            "url": target_url,
            "count": len(normed),
            "messages": normed,
            "read_only_disclosure": READ_ONLY_DISCLOSURE,
        }

    def gmail_search(
        self,
        keywords: Optional[str] = None,
        sender: Optional[str] = None,
        senders: Optional[List[str]] = None,
        recipient: Optional[str] = None,
        subject: Optional[str] = None,
        after: Optional[str] = None,
        before: Optional[str] = None,
        newer_than: Optional[str] = None,
        unread_only: bool = False,
        inbox_only: bool = False,
        has_attachment: bool = False,
        include_spam_trash: bool = False,
        limit: int = 10,
        messages_override: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Structured read-only Gmail search. Records compact refs into contextual working memory."""
        query = build_gmail_query(
            keywords=keywords, sender=sender, senders=senders, recipient=recipient,
            subject=subject, after=after, before=before, newer_than=newer_than,
            unread_only=unread_only, inbox_only=inbox_only, has_attachment=has_attachment,
            include_spam_trash=include_spam_trash,
        )
        limit = max(1, min(int(limit or 10), 50))

        if messages_override is not None:
            normed = [_normalize_message(m, source_mode="synthetic_fixture") for m in messages_override]
            filtered = self._filter_local_messages(
                normed, keywords=keywords, sender=sender, senders=senders,
                subject=subject, after=after, before=before, unread_only=unread_only,
                has_attachment=has_attachment,
            )[:limit]
            working_context.record_emails(filtered, query=query)
            return {
                "ok": True,
                "status": "VERIFIED",
                "source_mode": "synthetic_fixture",
                "query": query,
                "count": len(filtered),
                "messages": filtered,
                "scope_note": "Evaluated against explicitly supplied synthetic fixture (NOT live Gmail mailbox).",
            }

        res = self._fetch_via_chrome_cdp(query=query, limit=limit)
        if res.get("ok"):
            working_context.record_emails(res.get("messages") or [], query=query)
        return res

    @staticmethod
    def _filter_local_messages(
        messages: List[Dict[str, Any]],
        keywords: Optional[str] = None,
        sender: Optional[str] = None,
        senders: Optional[List[str]] = None,
        subject: Optional[str] = None,
        after: Optional[str] = None,
        before: Optional[str] = None,
        unread_only: bool = False,
        has_attachment: bool = False,
    ) -> List[Dict[str, Any]]:
        out = []
        sender_targets = [s.lower() for s in ([sender] if sender else []) + (senders or []) if s]
        kw_tokens = [t.lower() for t in re.findall(r"\w+", keywords or "") if len(t) > 1]
        for m in messages:
            if unread_only and m["is_read"]:
                continue
            if has_attachment and not m["has_attachments"]:
                continue
            if sender_targets:
                se = (m["sender_email"] + " " + m["sender"]).lower()
                if not any(st in se for st in sender_targets):
                    continue
            if subject and subject.lower() not in m["subject"].lower():
                continue
            if after and m["date"][:10] and m["date"][:10] < after.replace("/", "-"):
                continue
            if before and m["date"][:10] and m["date"][:10] > before.replace("/", "-"):
                continue
            if kw_tokens:
                hay = f"{m['subject']} {m['snippet']} {m['body']} {m['sender']}".lower()
                if not all(k in hay for k in kw_tokens):
                    continue
            out.append(m)
        out.sort(key=lambda x: x.get("date", ""), reverse=True)
        return out

    def gmail_list_recent(self, limit: int = 5, messages_override: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return self.gmail_search(inbox_only=True, limit=limit, messages_override=messages_override)

    def gmail_list_unread(self, limit: int = 10, messages_override: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return self.gmail_search(unread_only=True, inbox_only=True, limit=limit, messages_override=messages_override)

    def gmail_find_sender(self, sender: str, limit: int = 10, messages_override: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return self.gmail_search(sender=sender, limit=limit, messages_override=messages_override)

    def gmail_read_thread(self, thread_id: str, messages_override: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        if messages_override is not None:
            msgs = [_normalize_message(m, source_mode="synthetic_fixture") for m in messages_override if str(m.get("thread_id") or m.get("id")) == str(thread_id)]
            msgs.sort(key=lambda x: x.get("date", ""))
            return {"ok": bool(msgs), "thread_id": thread_id, "count": len(msgs), "messages": msgs, "source_mode": "synthetic_fixture"}
        res = self._fetch_via_chrome_cdp(query=f"in:anywhere", limit=20)
        if not res.get("ok"):
            return res
        msgs = [m for m in res.get("messages", []) if str(m.get("thread_id")) == str(thread_id)]
        return {"ok": bool(msgs), "thread_id": thread_id, "count": len(msgs), "messages": msgs, "source_mode": res.get("source_mode")}

    def gmail_find_reply(
        self,
        org_or_sender: str,
        case_keywords: Optional[List[str]] = None,
        messages_override: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if messages_override is not None:
            normed = [_normalize_message(m, source_mode="synthetic_fixture") for m in messages_override]
            res = classify_reply_type(org_or_sender, normed, case_keywords=case_keywords)
            res["source_mode"] = "synthetic_fixture"
            working_context.record_reply_check(org_or_sender, res)
            return res

        search_res = self._fetch_via_chrome_cdp(query=org_or_sender, limit=15)
        if not search_res.get("ok"):
            return search_res
        res = classify_reply_type(org_or_sender, search_res.get("messages", []), case_keywords=case_keywords)
        res["source_mode"] = search_res.get("source_mode")
        working_context.record_reply_check(org_or_sender, res)
        return res

    def gmail_sort(
        self,
        mode: str = "quick",
        limit: int = 15,
        messages_override: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Read-only Quick Sort / Deep Sort over retrieved messages.
        Never archives, deletes, marks read, or alters Gmail labels.
        """
        sort_mode = "deep" if str(mode or "quick").strip().lower().startswith("deep") else "quick"
        if messages_override is not None:
            msgs = [_normalize_message(m, source_mode="synthetic_fixture") for m in messages_override][:limit]
            source_mode = "synthetic_fixture"
        else:
            fetched = self.gmail_list_recent(limit=limit)
            if not fetched.get("ok"):
                return fetched
            msgs = fetched.get("messages") or []
            source_mode = fetched.get("source_mode", "live_gmail_chrome")

        classified = [classify_message(m) for m in msgs]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        deadlines: List[Dict[str, Any]] = []
        action_items: List[Dict[str, Any]] = []
        injections: List[str] = []

        # Deduplicate by id + subject/date
        seen = set()
        deduped = []
        for c in classified:
            key = (c["id"], c["subject"], c["date"][:16])
            if key in seen:
                continue
            seen.add(key)
            deduped.append(c)
            grouped.setdefault(c["primary_category"], []).append(c)
            if c["deadlines"]:
                deadlines.append({"subject": c["subject"], "sender": c["sender"], "deadlines": c["deadlines"]})
            if c["action_required"] or c["reply_requested"]:
                action_items.append({"subject": c["subject"], "sender": c["sender"], "reply_requested": c["reply_requested"], "deadlines": c["deadlines"]})
            if c["prompt_injection_detected"]:
                injections.append(c["id"] or c["subject"])

        result: Dict[str, Any] = {
            "ok": True,
            "mode": sort_mode,
            "read_only": True,
            "source_mode": source_mode,
            "total_messages": len(deduped),
            "category_counts": {k: len(v) for k, v in grouped.items()},
            "categories": grouped,
            "action_items": action_items,
            "deadlines": deadlines,
            "prompt_injections_quarantined": injections,
            "read_only_disclosure": READ_ONLY_DISCLOSURE,
        }
        if sort_mode == "deep":
            threads: Dict[str, List[Dict[str, Any]]] = {}
            for c in deduped:
                threads.setdefault(c["thread_id"] or c["id"], []).append(c)
            result["thread_count"] = len(threads)
            result["multi_message_threads"] = {tid: items for tid, items in threads.items() if len(items) > 1}
            result["awaiting_response_count"] = sum(1 for c in deduped if c["reply_requested"])
        return result

    def gmail_summarize(
        self,
        limit: int = 5,
        messages_override: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Produces a concise structured read-only summary with action, deadline, and reply flags."""
        sorted_res = self.gmail_sort(mode="quick", limit=limit, messages_override=messages_override)
        if not sorted_res.get("ok"):
            return sorted_res
        lines = [f"Email Summary ({sorted_res['total_messages']} messages, mode={sorted_res['source_mode']}, read-only):"]
        for cat, items in sorted_res["categories"].items():
            for it in items:
                flags = []
                if it["action_required"]:
                    flags.append("ACTION")
                if it["reply_requested"]:
                    flags.append("REPLY?")
                if it["deadlines"]:
                    flags.append(f"DUE: {', '.join(it['deadlines'])}")
                if it["prompt_injection_detected"]:
                    flags.append("UNTRUSTED-INJECTION-FLAGGED")
                flag_str = f" [{' | '.join(flags)}]" if flags else ""
                lines.append(f"- [{cat.upper()}] {it['sender']} — {it['subject']} ({it['date'][:16]}){flag_str}")
        summary_text = "\n".join(lines)
        working_context.record_result_text(summary_text)
        return {**sorted_res, "summary_text": summary_text}


gmail_adapter = GmailAdapter()
