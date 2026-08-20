"""
Declarative capture flows for the Nevio Service Center UI.

Why this exists: the goal-driven agent (server/engine/agent_loop.py) works out
its own route with a vision model, which costs roughly one LLM call per action
— 60-80 per run — and takes minutes. But the Create Order flow is *fixed*. Once
its route is known there is nothing left to reason about, so reasoning about it
every time is pure waste.

These specs record that route. A run through flow_runner.py makes zero LLM calls
and takes about as long as the application takes to respond.

Selectors: the application exposes `data-testid` on essentially every control,
which is far more stable than text or ARIA names — several controls have no
accessible name at all, so `get_by_role("radio", name="Round Trip")` does not
resolve even though the radio is plainly there. Every selector below was read
off the live UAT application, not guessed.

Keep the agent loop for what it is actually good at: an unfamiliar screen, a
changed flow, or a use case nobody has scripted yet.
"""
from typing import Any, Dict, List

# ── Targets ──────────────────────────────────────────────────────────────────
# A target is a dict naming one element. Preference order when writing a new
# step: testid > placeholder > text > role. `nth` disambiguates repeats — the
# outbound and return date fields share the DD/MMM/YYYY placeholders.


def tid(value: str, **kw) -> Dict[str, Any]:
    return {"testid": value, **kw}


def placeholder(value: str, nth: int = 0) -> Dict[str, Any]:
    return {"placeholder": value, "nth": nth}


def text(value: str, nth: int = 0) -> Dict[str, Any]:
    return {"text": value, "nth": nth}


# ── Actions ──────────────────────────────────────────────────────────────────

def fill(target: Dict[str, Any], value: str, label: str = "") -> Dict[str, Any]:
    return {"action": "fill", "target": target, "value": value, "label": label}


def click(target: Dict[str, Any], label: str = "", optional: bool = False) -> Dict[str, Any]:
    return {"action": "click", "target": target, "label": label, "optional": optional}


def press(key: str, label: str = "") -> Dict[str, Any]:
    return {"action": "press", "key": key, "label": label}


def pause(ms: int) -> Dict[str, Any]:
    return {"action": "wait", "ms": ms}


# ── Step ─────────────────────────────────────────────────────────────────────

def step(
    id: str,
    screen: str,
    actions: List[Dict[str, Any]] = None,
    *,
    manual_section: str = "",
    feature_id: str = "",
    milestone: str = "",
    capture: bool = True,
    settle_ms: int = 1500,
    expect_testid: str = "",
    expect_text: str = "",
    caption: str = "",
    critical: bool = True,
) -> Dict[str, Any]:
    """One documented screen.

    `manual_section` names the SCUI manual heading this screen documents, and
    `feature_id` the release-note feature it evidences — so one capture run
    feeds both document types without a second pass over the application.

    `critical=False` marks a step whose failure should not abandon the run:
    an optional panel worth a screenshot if present, but not load-bearing.
    """
    return {
        "id": id,
        "screen": screen,
        "actions": actions or [],
        "manual_section": manual_section,
        "feature_id": feature_id,
        "milestone": milestone or screen,
        "capture": capture,
        "settle_ms": settle_ms,
        "expect_testid": expect_testid,
        "expect_text": expect_text,
        "caption": caption,
        "critical": critical,
    }


# ── Placeholders substituted from run parameters ─────────────────────────────
# {origin} {destination} {depart_day} {depart_month} {depart_year}
# {return_day} {return_month} {return_year} {passengers}

CREATE_ORDER_ROUND_TRIP = {
    "id": "create_order_round_trip",
    "name": "Create Order — round trip",
    "description": (
        "The Drop 1 booking flow end to end: sign in, search, review offers, "
        "read fare rules, select a fare for each bound, enter passenger "
        "details, and reach order confirmation. Stops before payment."
    ),
    "trip_type": "Round Trip",
    "steps": [
        # Captured before signing in — the point of this screenshot is the
        # empty form, so the run must reach this step while it is still on
        # screen rather than after authentication has replaced it.
        step(
            "sign_in", "Sign in",
            [],
            manual_section="How to navigate to Service Center UI",
            milestone="Sign in",
            caption="The Simple Auth sign-in form.",
            expect_text="Sign in with Simple Auth",
            settle_ms=800,
        ),
        step(
            "submit_login", "Signing in",
            [{"action": "login", "label": "Sign in with Simple Auth"}],
            manual_section="How to navigate to Service Center UI",
            milestone="Sign in",
            capture=False,
            settle_ms=5000,
            expect_testid="from-input",
        ),
        step(
            "search_panel_empty", "Search panel",
            [],
            manual_section="Search Panel",
            feature_id="F1.1",
            milestone="Search flights",
            caption="The Create Order search panel as it appears on sign-in.",
            expect_testid="search-button",
        ),
        step(
            "trip_type", "Trip type",
            [click(tid("roundTrip-radio"), "Round Trip", optional=True)],
            manual_section="Trip Type",
            feature_id="F1.1",
            milestone="Search flights",
            capture=False,
        ),
        step(
            "travel_details", "Search panel — travel details entered",
            [
                fill(tid("from-input"), "{origin}", "Departure"),
                pause(900),
                fill(tid("to-input"), "{destination}", "Arrival"),
                pause(900),
                fill(placeholder("DD", 0), "{depart_day}", "Departure day"),
                fill(placeholder("MMM", 0), "{depart_month}", "Departure month"),
                fill(placeholder("YYYY", 0), "{depart_year}", "Departure year"),
                fill(placeholder("DD", 1), "{return_day}", "Return day"),
                fill(placeholder("MMM", 1), "{return_month}", "Return month"),
                fill(placeholder("YYYY", 1), "{return_year}", "Return year"),
                # Typing in a date field opens the calendar overlay, which
                # otherwise covers the form and lands in the screenshot.
                press("Escape", "close the calendar"),
            ],
            manual_section="Enter Travel Details",
            feature_id="F1.1",
            milestone="Search flights",
            caption="Origin, destination and travel dates entered.",
            settle_ms=2000,
        ),
        step(
            "offers", "Flight results",
            [click(tid("search-button"), "Search")],
            manual_section="Review Offers",
            feature_id="F1.2",
            milestone="Review offers",
            caption="Flight offers returned for the search criteria.",
            settle_ms=12000,
            expect_testid="flight-data-container-0",
        ),
        step(
            "fare_card", "Fare families",
            [click(tid("flight-price-column-0-0"), "the price of the first offer")],
            manual_section="Fare Card Details and Selection",
            feature_id="F1.3",
            milestone="Select offer",
            caption="Fare families available for the selected flight.",
            settle_ms=5000,
            expect_testid="flight-farecard-container-0",
        ),
        step(
            "terms_conditions", "Terms and conditions",
            [click(tid("flight-farecard-terms-tab-0"), "Terms & Conditions")],
            manual_section="Terms & Conditions/Fare Rules",
            feature_id="F1.25",
            milestone="Select offer",
            caption="Fare rules for the selected fare family.",
            settle_ms=2500,
            critical=False,
        ),
        step(
            "fare_services", "Fare services",
            [click(tid("flight-farecard-services-tab-0"), "Services")],
            manual_section="Fare Card Details and Selection",
            feature_id="F1.3",
            milestone="Select offer",
            caption="Services included in each fare family.",
            settle_ms=2000,
            critical=False,
        ),
        # Each fare family row carries its own Continue button and only the
        # selected one is enabled — clicking the price alone does not advance.
        step(
            "select_outbound", "Outbound fare selected",
            [click(text("Continue", 0), "Continue on the chosen fare")],
            manual_section="Cart Creation and Management",
            feature_id="F1.3",
            milestone="Select offer",
            caption="The outbound fare added to the cart.",
            settle_ms=7000,
        ),
        step(
            "select_return", "Return fare",
            [
                click(tid("flight-price-column-0-0"), "the return flight price"),
                pause(4000),
                click(text("Continue", 0), "Continue on the chosen return fare"),
            ],
            manual_section="Round trip review screen",
            feature_id="F1.2",
            milestone="Select offer",
            caption="The return fare selected for the round trip.",
            settle_ms=7000,
            critical=False,
        ),
        step(
            "passenger_details", "Passenger details",
            [click(text("Passenger details", 0), "Passenger details", optional=True)],
            manual_section="Passenger Details",
            feature_id="F1.10",
            milestone="Passenger details",
            caption="The passenger and contact details form.",
            settle_ms=6000,
            critical=False,
        ),
        step(
            "seats_services", "Seats and services",
            [click(text("Seats and Services", 0), "Seats and Services", optional=True)],
            manual_section="Services Selection (Optional)",
            milestone="Seats and services",
            caption="Seat map and optional services.",
            settle_ms=6000,
            critical=False,
        ),
        step(
            "order_confirmation", "Order confirmation",
            [click(text("Order Confirmation", 0), "Order Confirmation", optional=True)],
            manual_section="Order Confirmation",
            feature_id="F1.8",
            milestone="Order confirmation",
            caption="The order summary before payment.",
            settle_ms=6000,
            critical=False,
        ),
    ],
}

# One-way differs only in that there is no return date and no second bound.
CREATE_ORDER_ONE_WAY = {
    "id": "create_order_one_way",
    "name": "Create Order — one way",
    "description": "The one-way variant of the Create Order flow.",
    "trip_type": "Oneway",
    "steps": [
        s for s in CREATE_ORDER_ROUND_TRIP["steps"]
        if s["id"] not in ("select_return",)
    ],
}
# Swap in the one-way trip type and drop the return-date fills.
CREATE_ORDER_ONE_WAY["steps"] = [
    dict(s, actions=[
        a for a in s["actions"]
        if not (a["action"] == "fill" and a["target"].get("nth") == 1)
    ]) if s["id"] == "travel_details"
    else dict(s, actions=[click(tid("oneWay-radio"), "Oneway", optional=True)])
    if s["id"] == "trip_type"
    else s
    for s in CREATE_ORDER_ONE_WAY["steps"]
]


FLOWS = {
    f["id"]: f for f in (CREATE_ORDER_ROUND_TRIP, CREATE_ORDER_ONE_WAY)
}


def get_flow(flow_id: str) -> Dict[str, Any]:
    if flow_id not in FLOWS:
        raise KeyError(f"Unknown flow {flow_id!r}. Known: {', '.join(sorted(FLOWS))}")
    return FLOWS[flow_id]


def list_flows() -> List[Dict[str, str]]:
    return [
        {
            "id": f["id"],
            "name": f["name"],
            "description": f["description"],
            "steps": str(len(f["steps"])),
            "captures": str(sum(1 for s in f["steps"] if s["capture"])),
            "features": ",".join(sorted({s["feature_id"] for s in f["steps"] if s["feature_id"]})),
        }
        for f in FLOWS.values()
    ]
