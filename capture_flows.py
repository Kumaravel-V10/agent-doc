"""
Capture the application's screens with a scripted Playwright run.

The goal-driven agent works out its own route with a vision model — roughly one
LLM call per action, 60-80 per run, several minutes. The Create Order flow does
not change, so this walks the recorded route instead: no LLM calls, and it
finishes in about the time the application takes to answer.

    py -3 capture_flows.py --list
    py -3 capture_flows.py --flow create_order_round_trip
    py -3 capture_flows.py --flow create_order_one_way --origin HEL --destination LHR
    py -3 capture_flows.py --flow create_order_round_trip --show     # visible browser

Output lands in data/ui_evidence/<run_id>/ as numbered PNGs plus workflow.json,
the same shape an agent run produces, so the document assemblers treat the two
identically.

If a step fails, workflow.json records the failure and the data-testids visible
at that moment — enough to repair the step in server/engine/flow_spec.py
without re-deriving the route by hand.
"""
import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timedelta

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from playwright.async_api import async_playwright

from server.engine import browser_agent, flow_runner, flow_spec

APP_URL = "https://app-aai-uat-wapp-neu-01.azurewebsites.net/en"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def default_dates(depart_in: int, return_in: int):
    d = datetime.now() + timedelta(days=depart_in)
    r = datetime.now() + timedelta(days=return_in)
    fmt = lambda x: (f"{x.day:02d}", x.strftime("%b").upper(), str(x.year))
    return fmt(d), fmt(r)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list the available flows and exit")
    ap.add_argument("--flow", default="create_order_round_trip")
    ap.add_argument("--url", default=APP_URL)
    ap.add_argument("--origin", default="HEL")
    ap.add_argument("--destination", default="LHR")
    ap.add_argument("--depart-in", type=int, default=30, help="days from today for the outbound date")
    ap.add_argument("--return-in", type=int, default=37, help="days from today for the return date")
    ap.add_argument("--passengers", default="1")
    ap.add_argument("--name", default="QA Tester")
    ap.add_argument("--email", default="qa.tester@example.com")
    ap.add_argument("--office", default="TEST01")
    ap.add_argument("--show", action="store_true", help="run with a visible browser window")
    ap.add_argument("--keep-going", action="store_true",
                    help="continue past a failed critical step instead of stopping")
    ap.add_argument("--run-id", default="")
    args = ap.parse_args()

    if args.list:
        print(f"{'id':30} {'captures':9} {'features':26} name")
        print("-" * 96)
        for f in flow_spec.list_flows():
            print(f"{f['id']:30} {f['captures']:9} {f['features'][:26]:26} {f['name']}")
        return 0

    try:
        flow = flow_spec.get_flow(args.flow)
    except KeyError as e:
        print(e)
        return 2

    (dd, dmm, dyy), (rd, rmm, ryy) = default_dates(args.depart_in, args.return_in)
    params = {
        "origin": args.origin.upper(), "destination": args.destination.upper(),
        "depart_day": dd, "depart_month": dmm, "depart_year": dyy,
        "return_day": rd, "return_month": rmm, "return_year": ryy,
        "passengers": args.passengers,
        "login_name": args.name, "login_email": args.email, "login_office": args.office,
    }

    run_id = args.run_id or f"scripted_{uuid.uuid4().hex[:8]}"
    evidence_dir = os.path.join(DATA_DIR, "ui_evidence", run_id)

    print(f"Flow        : {flow['name']}  ({flow['id']})")
    print(f"Application : {args.url}")
    print(f"Search      : {params['origin']} -> {params['destination']}  "
          f"{dd}-{dmm}-{dyy}" + (f" / return {rd}-{rmm}-{ryy}" if flow.get('trip_type') != 'Oneway' else ""))
    print(f"Evidence    : data/ui_evidence/{run_id}/\n")

    async def on_event(event):
        if event["type"] == "step_start":
            print(f"  [{event['index'] + 1:2}/{event['total']}] {event['title']}...", end="", flush=True)
        elif event["type"] == "step_done":
            mark = "ok" if event["reached"] else f"MISSED ({event['outcome'][:52]})"
            shot = f" -> {event['screenshot']}" if event.get("screenshot") else ""
            print(f" {mark}{shot}")
        elif event["type"] == "log":
            print(f"      {event['message']}")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=not args.show)
        context = await browser.new_context(viewport={"width": 1600, "height": 1000})
        page = await context.new_page()
        try:
            await page.goto(args.url, wait_until="domcontentloaded", timeout=45000)
            await browser_agent.settle(page)
            # Signing in is the flow's own first step, not a preamble: the
            # sign-in screenshot has to be taken while that form is still on
            # screen. Doing it here instead produced a "Sign in" figure that
            # was actually a picture of the search panel.
            result = await flow_runner.run_flow(
                page, flow, params, evidence_dir,
                on_event=on_event,
                stop_on_critical_failure=not args.keep_going,
            )
        finally:
            await browser.close()

    result.update({"run_id": run_id, "app_url": args.url, "captured_at": datetime.utcnow().isoformat()})
    with open(os.path.join(evidence_dir, "workflow.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print(f"\n{'-' * 60}")
    print(f"outcome    : {result['outcome']}" + (f" — {result['reason']}" if result["reason"] else ""))
    print(f"screens    : {result['reached']} of {result['step_count']} reached, {result['captured']} captured")
    print(f"duration   : {result['duration_seconds']}s  (no LLM calls)")
    print(f"evidence   : data/ui_evidence/{run_id}/workflow.json")

    missed = [s for s in result["steps"] if not s["verified"]]
    if missed:
        print(f"\n{len(missed)} step(s) did not reach their screen:")
        for s in missed:
            print(f"  - {s['id']}: {s['note'] or 'action failed'}")
        print("  workflow.json lists the data-testids visible at each failure.")
    return 0 if result["outcome"] in ("completed", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
