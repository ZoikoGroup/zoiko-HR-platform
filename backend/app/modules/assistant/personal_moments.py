"""
modules/assistant/personal_moments.py — fixed answers for two moments where a person needs care before information: a
death in the family, and someone telling Mira they are being mistreated at work.

Written by people, not by the model: "submit a leave request through the Time Requests screen" was the reply to "my
grandmother passed away", and "your organization hasn't published a policy on this" the reply to someone who was scared.
Questions about the policy itself ("what is the bereavement policy?") are not caught here and keep their normal answer.
"""
from __future__ import annotations

import re

_FAMILY = (r"(?:(?:grand|step|god)?(?:mother|father|parents?|son|daughter|child)|grand\s?(?:ma|pa)|mom|mum|dad|amma|nanna|wife|husband|spouse|partner|brother|sister|"
           r"sibling|uncle|aunt|cousin|baby|friend|(?:mother|father|brother|sister)[\s-]in[\s-]law|family\s+member|relative)")
_LOSS = re.compile(rf"\bmy\s+(?:\w+\s+)?{_FAMILY}\b.{{0,25}}\b(?:passed\s+away|died|expired|is\s+dead|is\s+no\s+more|passed\s+(?:on|last|this|yesterday))\b"
                   rf"|\b(?:lost|losing)\s+my\s+(?:\w+\s+)?{_FAMILY}\b|\b(?:death|loss)\s+(?:in|of)\s+(?:my|the)\s+(?:family|{_FAMILY})\b", re.I)

_WHO = r"(?:manager|boss|supervisor|lead|colleague|co-?worker|teammate|director|hr|he|she|they|someone|somebody|a\s+man|a\s+woman|people|guy)"
_HARM = re.compile(
    r"\b(?:touch(?:ed|es|ing)|grop(?:ed|es|ing)|kiss(?:ed|es|ing)|grabb(?:ed|ing)|hit(?:s|ting)?|slapp(?:ed|ing)|push(?:ed|es|ing)|stalk(?:ed|s|ing)|molest\w*|"
    r"assault\w*|threaten(?:ed|s|ing)?|harass(?:ed|es|ing)?|bull(?:ied|ies|ying)|humiliat(?:ed|es|ing)|insult(?:ed|s|ing)|abus(?:ed|es|ing)|blackmail\w*)\s+(?:at\s+)?me\b"
    r"|\b(?:shout|yell|scream|swear)(?:s|ed|ing)?\s+at\s+me\b"
    r"|\bi(?:['’]?m|\s+am|\s+was|\s+have\s+been|['’]?ve\s+been)\s+(?:being\s+|getting\s+)?(?:sexually\s+)?(?:harassed|bullied|threatened|assaulted|abused|molested|stalked|groped)\b"
    rf"|\b(?:scared|afraid|frightened|terrified)\s+of\s+(?:my\s+)?{_WHO}\b|\bfeel\s+(?:unsafe|threatened)\b.{{0,40}}\b(?:work|office|manager|boss|him|her)\b", re.I)

_RULE = re.compile(r"\bpolic(?:y|ies)\b|\bhow\s+(?:many|much|long)\b|\bentitle\w*|\bwhat\s+(?:counts|is\s+considered)\b", re.I)

LOSS = ("I'm very sorry for your loss. Please take the time you need.\n\n"
        "When you're ready, you can request time off in **Leaves → Apply Leave**, or tell me the dates here (for example "
        "\"book bereavement leave from Monday to Wednesday\") and I'll prepare the request for you to check. If you can't do that now, "
        "a short message to {who} is enough for today. I can also tell you what your company's policy says about bereavement leave.")

HARM = ("I'm sorry this is happening to you. It isn't your fault, and you don't have to deal with it alone.\n\n"
        "**If you're in danger or have been hurt, contact your local emergency services now.**\n\n"
        "When you're safe:\n"
        "- You can report it without going through your manager. {contact}\n"
        "- If you can, write down what happened, when, where, and who saw it, and keep any messages.\n"
        "- You decide what to share here. I don't judge what happened or pass on this chat, so a person needs to hear it from you to act on it.\n\n"
        "I can also tell you what your company's policy says about harassment and complaints.")


def kind_of(text: str) -> str | None:
    text = text or ""
    if _RULE.search(text):
        return None
    if _HARM.search(text):
        return "harm"
    return "loss" if _LOSS.search(text) else None


def answer(kind: str, role: str) -> str:
    if kind == "loss":
        return LOSS.format(who="your manager or HR" if role in ("employee", "manager") else "a colleague who can cover for you")
    return HARM.format(contact="Use **Talk to HR** just below, or speak to someone in HR you trust." if role in ("employee", "manager") else
                       "Speak to another member of the HR team or a senior leader you trust; if they are involved, an outside adviser or your "
                       "local labour authority can help.")
