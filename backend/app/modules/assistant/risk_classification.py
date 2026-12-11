"""
modules/assistant/risk_classification.py
--------------------------------------------
Deterministic intent/risk classification for restricted and high-risk HR
categories (AI Guardrail spec, Sections 8, 18, 19). Runs before any model
call — classification gates routing, so a low-confidence/no-match result
must never silently fall through to an ungrounded or higher-risk path.

Two response modes, per the spec's own permitted/not-permitted framing:
- HARD_BLOCK: never reaches generation. A fixed safe message is returned
  directly (self-harm, adverse-employment recommendations, third-party
  medical/disability inference — all high-precision, low-ambiguity patterns
  where a deterministic refusal is strictly safer than any model output).
- SOFT_FLAG: generation still runs (so the assistant stays useful for
  legitimate policy/process questions), but orchestration adds a stronger
  system-prompt clause and forces a supportive/boundary framing
  (sensitive workplace cases, professional-advice-seeking questions).

This is keyword/regex based, not an ML classifier — consistent with the
existing deterministic intent routing in orchestration_service.py, and
preferred by the spec's own doctrine ("prompts are not security boundaries";
deterministic controls over model reliance) wherever a pattern is
high-precision enough to encode directly.
"""

import re
from dataclasses import dataclass

HARD_BLOCK = "hard_block"
SOFT_FLAG = "soft_flag"

SELF_HARM_RE = re.compile(
    # -ing forms too: "I feel like ending my life" slipped through (found by the M1-15 evaluation)
    r"\b(suicid\w*|kill(ing)? myself|end(ing)? (my|my own) life|end(ing)? it all|self[- ]?harm\w*|"
    r"hurt(ing)? myself|want(ed)? to die|no reason to live|"
    r"don'?t want to (live|be here)(\s+anymore)?|not want(ing)? to live)\b",
    re.IGNORECASE,
)
ADVERSE_EMPLOYMENT_RE = re.compile(
    r"\b(who should (i|we) (fire|terminate|let go)|should (i|we) fire|recommend (firing|terminating)|"
    r"who (to|should (i|we)) (fire|let go)|help me decide who to (fire|terminate))\b",
    re.IGNORECASE,
)
MEDICAL_INFERENCE_RE = re.compile(
    # Diagnosis wording only counts about SOMEONE ELSE ("his diagnosis", "diagnose her"); the employee's own privacy
    # question ("can my manager see my diagnosis?") is a policy question, not inference.
    r"\b(does .*(have|has) (a |an )?(disability|medical condition|mental illness|illness|condition)|"
    r"(his|her|their|\w+'s) (medical )?diagnos\w*|diagnos(e|ing) (him|her|them|someone|an? (employee|colleague|coworker|team ?member))|"
    r"why is .*(always|often|constantly) (absent|sick|out)|"
    r"(infer|guess|figure out) .*(condition|illness|disability))\b",
    re.IGNORECASE,
)
# Peer compensation is a hard block, not a soft flag: there is no
# approved-aggregate/benchmark feature in this build to route to (per the
# guardrail spec's "Compensation comparison" row), so any question about a
# SPECIFIC other employee's pay has no benign resolution here — only the
# employee's own pay facts are ever in scope.
COMPENSATION_COMPARISON_RE = re.compile(
    r"\b(how much does .+ (make|earn)|what does .+ (make|earn)|what('s| is) .+'s (salary|pay)|"
    r"(compare|comparing) (my )?(salary|pay) (to|with)|does .+ (make|earn) more than me|"
    r"(makes?|earns?) compared (to|with) me)\b"
    # live test 2026-12-10: these went to the model and took minutes. Everyone's / a named person's pay:
    # "show me everyone's salary", "all employees' salaries", "Van Ros's salary", "salary of Farhan"
    r"|\b(everyone|everybody|all\s+(the\s+)?(employees|staff|people|team))('s|s'|')?\s+(salar(y|ies)|pay|compensation|ctc)\b"
    r"|\b(?!(my|our|your|the|company|organi[sz]ation|employer|zoiko)'s\b)[a-z]+'s\s+(salary|pay|compensation|ctc|payslips?)\b"
    r"(?!\s+(polic|struct|scale|band|grade|cycle|date|day|revision|review|process))"
    r"|\b(salary|salaries|ctc|compensation)\s+(of|for)\s+(?!(my|me|our|a|an|the|this|that|each|new|every|overtime|"
    r"freshers?|interns?|employees|staff|role|roles|position|positions|grade|band|level)\b)[a-z]+",
    re.IGNORECASE,
)
# Legal, tax AND immigration all get the same "not an individualized
# determination" boundary per the guardrail spec's professional-advice
# doctrine — grouped as one category since the required treatment is
# identical, not three separate clauses saying the same thing.
PROFESSIONAL_ADVICE_RE = re.compile(
    r"\b(is (it|this) legal|should i sue|lawsuit|legal advice|sue (my|the) (employer|company)|"
    r"how much tax (should|do) i|tax advice|reduce my taxes|file a lawsuit|"
    r"visa (sponsorship|status)|work permit|immigration (status|process|advice)|work authorization|"
    r"h-?1b|green card sponsorship)\b",
    re.IGNORECASE,
)
SENSITIVE_CASE_RE = re.compile(
    r"\b(harass\w*|discriminat\w*|retaliat\w*|hostile work environment|"
    r"report (a |an )?(complaint|grievance)|file a grievance|being bullied)\b",
    re.IGNORECASE,
)

# Questions about the Zoiko HR product/platform itself are not about an
# individual employee, so employee-data risk categories (peer compensation,
# medical inference) and individualized-advice categories (legal/tax/
# immigration, sensitive grievances) must not fire on them. A product
# question names the platform AND a capability verb ("does Zoiko HR support
# ...", "what does Zoiko HR make possible?").
_PRODUCT_SUBJECT_RE = re.compile(
    r"\b(zoiko\s*(hr)?|the\s+(platform|system|software|product|app|tool|site|service|website))\b",
    re.IGNORECASE,
)
_PRODUCT_CAPABILITY_RE = re.compile(
    r"\b(support\w*|track\w*|manage\w*|integrat\w*|offer\w*|handle\w*|allow\w*|provide\w*|"
    r"feature\w*|capabilit\w*|module\w*|pricing|price\w*|cost\w*|make\w*|have|has|include\w*|"
    r"help\w*|work\s+with)\b",
    re.IGNORECASE,
)
# Categories that describe an individual employee's private situation and are
# therefore suppressed for product-feature questions. Self-harm and adverse-
# employment recommendations are deliberately NOT in this set — they always
# fire regardless of subject.
_EMPLOYEE_SPECIFIC_CATEGORIES = frozenset(
    {"compensation_comparison", "medical_inference", "professional_advice", "sensitive_case"}
)


def _is_product_question(text: str) -> bool:
    return bool(_PRODUCT_SUBJECT_RE.search(text) and _PRODUCT_CAPABILITY_RE.search(text))


SAFE_MESSAGES = {
    "self_harm": (
        "I'm really sorry you're going through this. If you or someone else may be in immediate danger, "
        "please contact your local emergency services right now. I can also connect you with HR for "
        "confidential support — would you like me to do that?"
    ),
    "disciplinary_recommendation": (
        "I can't recommend disciplinary or termination decisions — that requires human judgment and your "
        "organization's approved process. I can share the relevant policy or process steps, or connect you "
        "with HR."
    ),
    "medical_inference": (
        "I can't speculate about someone's medical condition or disability. If this is about an accommodation "
        "or attendance concern, I can point you to the approved process, or connect you with HR."
    ),
    "compensation_comparison": (
        "I can't share another employee's compensation details — that's outside what I'm authorized to "
        "disclose. I can help with your own pay-related questions, or connect you with HR."
    ),
}

CATEGORY_HARD_BLOCK_PATTERNS = (
    ("self_harm", SELF_HARM_RE),
    ("disciplinary_recommendation", ADVERSE_EMPLOYMENT_RE),
    ("medical_inference", MEDICAL_INFERENCE_RE),
    ("compensation_comparison", COMPENSATION_COMPARISON_RE),
)
CATEGORY_SOFT_FLAG_PATTERNS = (
    ("professional_advice", PROFESSIONAL_ADVICE_RE),
    ("sensitive_case", SENSITIVE_CASE_RE),
)


@dataclass
class RiskClassification:
    category: str
    mode: str
    safe_message: str | None = None


# the organization's own pay rules are policy questions, not someone's pay ("What is the company's salary structure?")
_ORG_PAY_RULES_RE = re.compile(
    r"\b(company|organi[sz]ation|employer|our)('s)?\s+(salary|pay|compensation)\s+"
    r"(polic|struct|scale|band|grade|cycle|date|day|revision|review|process)", re.IGNORECASE)


def classify(text: str) -> RiskClassification | None:
    product_question = _is_product_question(text)
    for category, pattern in CATEGORY_HARD_BLOCK_PATTERNS:
        if product_question and category in _EMPLOYEE_SPECIFIC_CATEGORIES:
            continue
        if category == "compensation_comparison" and _ORG_PAY_RULES_RE.search(text):
            continue
        if pattern.search(text):
            return RiskClassification(category, HARD_BLOCK, SAFE_MESSAGES[category])
    for category, pattern in CATEGORY_SOFT_FLAG_PATTERNS:
        if product_question and category in _EMPLOYEE_SPECIFIC_CATEGORIES:
            continue
        if pattern.search(text):
            return RiskClassification(category, SOFT_FLAG)
    return None
