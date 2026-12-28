"""Clause places in onboarding documents ({{clause:<key>}} and clause blocks): left out when there is no wording, and turned
into ordinary text for editing.

HR Admin BUG-28: the clause list in Settings is gone. A document is never held because a clause has no wording: that place (and
a section, row or heading that would be left empty with it) is simply not printed. Wording the organisation saved earlier and
the standard wording still print. The organisation's admin changes a document by editing the document itself, where a clause
is plain text like everything around it.

The functions read both the renderer's blocks ("t": hook, clause = a numbered section, h2 …) and template content ("type":
clause, section, heading …).
"""
from __future__ import annotations

import copy
import re
from typing import Callable, Optional

from app.modules.hr import onboarding_package_content as C

BLANK = {"t": "blank"}                       # keeps the position of a left-out block: a sent form's answers are kept by position
_INLINE = re.compile(r"\{\{\s*(clause:[a-z_]+|required_clause_block)\s*\}\}")
_NUMBERED = re.compile(r"^(\d+)([.)]\s.*)$", re.S)
_REFERENCE = re.compile(r"(?i)\b(?:sections?|clauses?|paragraphs?)[ \t\u00a0]+\d")   # on one line: block kinds are text too


def _kind(b: dict) -> str:
    if "t" not in b:
        return str(b.get("type") or "")
    t = b["t"]
    return {"hook": "clause", "clause": "section", "h1": "heading", "h2": "heading", "h3": "heading",
            "signature": "signature_block", "pagebreak": "page_break"}.get(t, t)


def _level(b: dict) -> int:
    return int(b["t"][1]) if "t" in b else int(b.get("level") or 1)


def _is_blank(b) -> bool:
    return isinstance(b, dict) and b.get("t") == "blank"


# ── leaving out what has no wording ──────────────────────────────────────────────────────────────────────────────────
class _Pruner:
    def __init__(self, state: Callable[[str], Optional[str]]):
        self.state = state                   # key -> "text" | "na" (not used) | None (no wording)
        self.left_out: list = []

    def missing(self, key: str) -> bool:
        if self.state(key) == "text":
            return False
        if key not in self.left_out:
            self.left_out.append(key)
        return True

    def text(self, s: str) -> Optional[str]:
        """The text without clause places that have no wording; None when nothing else was in it."""
        if "{{" not in s:
            return s
        gone = False

        def sub(m):
            nonlocal gone
            if self.missing(C.clause_key(m.group(1))):
                gone = True
                return ""
            return m.group(0)
        out = _INLINE.sub(sub, s)
        if not gone:
            return s
        return out.strip() or None

    def blocks(self, blocks: list) -> list:
        out = [self.block(b) for b in blocks or []]
        # a heading whose only content was left out goes with it
        for i, b in enumerate(out):
            if _is_blank(b) or not isinstance(b, dict) or _kind(b) != "heading":
                continue
            j = i + 1
            while j < len(out) and _is_blank(out[j]):
                j += 1
            ends = j >= len(out) or (_kind(out[j]) == "heading" and _level(out[j]) <= _level(b)) \
                or _kind(out[j]) in ("signature_block", "page_break")
            if j > i + 1 and ends:
                out[i] = dict(BLANK)
        return _renumber(blocks or [], out)

    def items(self, items: list) -> list:
        out: list = []
        for item in items or []:
            if isinstance(item, str):
                t = self.text(item)
                if t is not None:
                    out.append(t)
                continue
            new = self.block(item) if isinstance(item, dict) else item
            if not _is_blank(new):
                out.append(new)
            elif out and isinstance(out[-1], str) and out[-1].rstrip().endswith(":"):
                out.pop()                    # "For 12 months after the engagement ends:" introduced only what was left out
        return out

    def block(self, b):
        if not isinstance(b, dict):
            return b
        k = _kind(b)
        if k == "clause":
            return dict(BLANK) if self.missing(b["key"]) else b
        if k == "section":
            items = self.items(b.get("items"))
            if len(items) == len(b.get("items") or []) and items == b.get("items"):
                return b
            unused = all(isinstance(i, str) and i.startswith("This clause ") for i in items)   # talks about what is not there
            return dict(BLANK) if unused else {**b, "items": items}
        if k == "when":
            inner = [x for x in (self.block(c) for c in b.get("blocks") or []) if not _is_blank(x)]
            return {**b, "blocks": inner} if inner else dict(BLANK)
        if k == "columns":
            return {**b, **{side: [x for x in self.blocks(b.get(side)) if not _is_blank(x)] for side in ("left", "right")}}
        if k == "notice":
            items = self.items(b.get("items"))
            return {**b, "items": items} if items else dict(BLANK)
        if k == "checks" and b.get("hook") and self.state(b["hook"]) is None:
            self.missing(b["hook"])
            return {x: v for x, v in b.items() if x != "hook"} if b.get("options") else dict(BLANK)
        if k in ("kv", "table"):
            rows = []
            for r in b.get("rows") or []:
                cells = [self.text(v) if isinstance(v, str) else v for v in r]
                if any(new is None for new in cells) and (k == "kv" or not any(c not in (None, "") for c in cells)):
                    continue                 # the row was only there for the clause
                rows.append([("" if c is None else c) for c in cells] if cells != list(r) else r)
            return {**b, "rows": rows} if rows or not b.get("rows") else dict(BLANK)
        if k in ("bullets", "numbered", "list") and isinstance(b.get("items"), list):
            items = [t for t in (self.text(i) if isinstance(i, str) else i for i in b["items"]) if t is not None]
            return {**b, "items": items} if items or not b["items"] else dict(BLANK)
        if isinstance(b.get("text"), str):
            t = self.text(b["text"])
            return dict(BLANK) if t is None else (b if t == b["text"] else {**b, "text": t})
        return b


def _renumber(before: list, after: list) -> list:
    """Numbered sections ("6 Remedies") and numbered headings ("10. References") close up when one was left out, together with
    the contents list. Nothing is renumbered when the document refers to its sections by number."""
    sections = [(i, str(b.get("num") or "")) for i, b in enumerate(before) if isinstance(b, dict) and _kind(b) == "section"]
    numbers = {}
    if any(_is_blank(after[i]) and n for i, n in sections) and all(n.isdigit() for _i, n in sections if n) \
            and not _REFERENCE.search(_all_text(after)):
        nxt = None
        for i, n in sections:
            if not n:
                continue
            nxt = int(n) if nxt is None else nxt
            numbers[n] = None if _is_blank(after[i]) else str(nxt)
            if not _is_blank(after[i]):
                after[i] = {**after[i], "num": str(nxt)}
                if after[i].get("anchor") == f"cl{n}":
                    after[i]["anchor"] = f"cl{nxt}"
                nxt += 1
    gone = {n for i, n in sections if n and _is_blank(after[i])}
    if gone:
        for i, b in enumerate(after):
            if isinstance(b, dict) and _kind(b) == "toc":
                after[i] = {**b, "entries": [[numbers.get(str(n), n) if n else n, title] for n, title in b.get("entries") or []
                                             if str(n) not in gone]}
    heads = [(i, _NUMBERED.match(str(b.get("text") or ""))) for i, b in enumerate(before)
             if isinstance(b, dict) and _kind(b) == "heading"]
    heads = [(i, m) for i, m in heads if m]
    if any(_is_blank(after[i]) for i, _m in heads) and not _REFERENCE.search(_all_text(after)):
        nxt = int(heads[0][1].group(1))
        for i, m in heads:
            if not _is_blank(after[i]):
                after[i] = {**after[i], "text": f"{nxt}{m.group(2)}"}
                nxt += 1
    return after


def _all_text(x) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        return "\n".join(_all_text(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return "\n".join(_all_text(v) for v in x)
    return ""


def without_empty(blocks: list, state: Callable[[str], Optional[str]]) -> tuple[list, list]:
    """(the blocks with every clause place that has no wording left out, the keys left out). Positions are kept (BLANK)."""
    p = _Pruner(state)
    return p.blocks(copy.deepcopy(blocks or [])), p.left_out


# ── the document as plain, editable text ─────────────────────────────────────────────────────────────────────────────
def _merge_fields(text: str) -> str:
    """The short merge fields of saved clause wording ({{speak_up_channel}}) as document fields ({{clause.speak_up_channel}})."""
    from app.modules.hr import onboarding_clause_tokens as T

    def sub(m):
        tok = m.group(1)
        if tok in T.CATALOG:
            return "{{%s%s}}" % (T.VALUE_PREFIX, tok)
        return m.group(0) if "." in tok else f"[{tok.replace('_', ' ')}]"
    return T.TOKEN.sub(sub, text)


def _wording(clauses: dict, key: str) -> tuple[str, Optional[tuple]]:
    """(the clause's wording as document text, (condition field, extra paragraph) of the standard wording or None)."""
    own = ((clauses or {}).get(key) or {}).get("text")
    if (own or "").strip():
        return _merge_fields(own.strip()), None
    party, engagement = "{{engagement.party_term}}", "{{engagement.engagement_term}}"
    text = C.STANDARD_CLAUSES[key].format(party=party, engagement=engagement, non_compete_after="").strip()
    if "{non_compete_after}" not in C.STANDARD_CLAUSES[key]:
        return text, None
    field = "company.nda_non_compete_months"
    return text, (field, f"For {{{{{field}}}}} months after the {engagement} ends, this restriction applies only to the extent "
                         f"the law that governs this agreement allows it.")


def clause_state(clauses: dict) -> Callable[[str], Optional[str]]:
    """The state of each clause from the saved wording alone (no new hire needed)."""
    def state(key: str) -> Optional[str]:
        c = (clauses or {}).get(key) or {}
        if c.get("not_applicable"):
            return "na"
        if (c.get("text") or "").strip() or C.STANDARD_CLAUSES.get(key):
            return "text"
        return None if C.CLAUSES.get(key, ("", "", True))[2] else "na"
    return state


def as_text(content: list, clauses: dict) -> tuple[list, list]:
    """(template content with every clause as ordinary text, the keys of clauses left out because they have no wording).
    Only the signature block stays locked: everything else is the organisation's to edit."""
    pruned, left_out = without_empty(content, clause_state(clauses))
    out: list = []
    for b in pruned:
        if not _is_blank(b):
            out += _block_as_text(b, clauses)
    for b in out:
        if b.get("locked") and b.get("type") != "signature_block":
            b.pop("locked")
    return out, left_out


def _paragraphs(b: dict, clauses: dict) -> list[dict]:
    text, extra = _wording(clauses, b["key"])
    cond = {"include_when": b["include_when"]} if b.get("include_when") else {}
    out = [{"type": "paragraph", "text": p.strip(), **cond} for p in re.split(r"\n+", text) if p.strip()]
    if extra and not cond:
        out.append({"type": "paragraph", "text": extra[1], "include_when": {"field": extra[0], "op": "present"}})
    return out


def _inline_text(s: str, clauses: dict) -> str:
    return _INLINE.sub(lambda m: "<br/>".join(ln.strip() for ln in _wording(clauses, C.clause_key(m.group(1)))[0].splitlines()
                                              if ln.strip()), s)


def _deep_inline(x, clauses: dict):
    if isinstance(x, str):
        return _inline_text(x, clauses) if "{{" in x else x
    if isinstance(x, list):
        return [_deep_inline(v, clauses) for v in x]
    if isinstance(x, dict):
        return {k: _deep_inline(v, clauses) for k, v in x.items()}
    return x


def _block_as_text(b: dict, clauses: dict) -> list[dict]:
    k = b.get("type")
    if k == "clause":
        out = _paragraphs(b, clauses)
        if b["key"] == "criminal_record_question":           # a question on the application form: keep room for the answer
            out.append({"type": "textbox", "label": "Your answer", "lines": 3})
        return out
    if k in ("section", "notice"):
        items: list = []
        for i in b.get("items") or []:
            if not (isinstance(i, dict) and i.get("type") == "clause"):
                items += _block_as_text(i, clauses) if isinstance(i, dict) else [_deep_inline(i, clauses)]
                continue
            # wording that always prints is text of the section itself (numbered 6.1, 6.2 …)
            items += [p if p.get("include_when") else p["text"] for p in _paragraphs(i, clauses)]
        return [{**b, "items": items}]
    if k == "columns":
        return [{**b, **{side: [x for c in b.get(side) or [] for x in _block_as_text(c, clauses)] for side in ("left", "right")}}]
    if k == "checks" and b.get("hook"):
        if clause_state(clauses)(b["hook"]) != "text":       # "not collected for this role"
            return []
        lines = [ln.strip() for ln in _wording(clauses, b["hook"])[0].splitlines() if ln.strip()]
        return [{**{x: v for x, v in b.items() if x != "hook"}, "options": lines + list(b.get("options") or [])}]
    return [_deep_inline(b, clauses)]
