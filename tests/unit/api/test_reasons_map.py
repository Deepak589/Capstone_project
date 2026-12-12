"""The web app explains each Not enough info code in plain words. A new backend code with no
entry would show up as a bare code, so this fails until it gets one."""

import re
from pathlib import Path

from filingcheck.application.check_numeric import NeiReason

REASONS = Path(__file__).parents[3] / "web" / "app" / "app" / "reasons.ts"
AGENT_CODES = {
    "step_cap",
    "spend_cap",
    "no_valid_citation",
    "low_confidence",
    "quote_check_failed",
    "quote_does_not_back_label",
    "agent_not_enough_info",
}


def test_every_not_enough_info_code_has_a_plain_reason_in_the_ui() -> None:
    keys = set(re.findall(r"^\s+(\w+): ", REASONS.read_text(), re.MULTILINE))
    assert {r.value for r in NeiReason} | AGENT_CODES <= keys
