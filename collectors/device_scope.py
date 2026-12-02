"""Conservative explicit medical-device terminology, not generic devices."""
import re

_PATTERN = re.compile(r'\b(?:medical[\s-]+devices?|in[\s-]+vitro[\s-]+diagnostics?(?:[\s-]+(?:medical[\s-]+)?devices?)?|ivds?|investigational[\s-]+device[\s-]+exemptions?)\b', re.I)


def has_explicit_device_term(text):
    return isinstance(text, str) and bool(_PATTERN.search(text))


def device_term_count(text):
    """Count explicit medical-device terms in a text (0 when not a string)."""
    return len(_PATTERN.findall(text)) if isinstance(text, str) else 0


def has_substantive_device_scope(text, minimum=2):
    """True only when a text *repeatedly* names a medical device.

    A single incidental mention (for example a colour-additive rule that defines
    what a colour additive is not) must not pull a non-device document into the
    ledger. Two or more explicit mentions are used as the minimum bar for
    body-text-only evidence.
    """
    return device_term_count(text) >= minimum
