"""
Browser agent — drives a live web application via Playwright for a
documentation walkthrough, and reports what it sees in a form an LLM can
act on reliably.

Replaces the earlier site_crawler.py, whose central defect was an
addressing mismatch: it *enumerated* elements by ARIA role (naming them
from aria-label/placeholder) but *acted* on them via
`page.get_by_text(name).first`. A textbox named by its placeholder has no
matching text node, an icon button named by aria-label has none either,
and `.first` frequently bound a non-interactive ancestor -- so most
actions could never succeed.

Here, every interactive element is stamped with a `data-agent-ref`
attribute during the snapshot, the LLM chooses a ref, and the action is
performed against that exact attribute. Enumeration and actuation use one
addressing scheme, so what the model picks is what gets clicked.
"""
import base64
import hashlib
import re
from typing import Any, Dict, List, Optional

from playwright.async_api import Page

REF_ATTR = "data-agent-ref"

# Text that changes on its own (clocks, timers, dates) would otherwise make
# every reading of the same screen look like a new one.
_VOLATILE = re.compile(r"\d{1,2}:\d{2}(:\d{2})?|\b\d{4}-\d{2}-\d{2}\b")

# One round-trip does the whole job: clear stale refs, find visible
# interactive elements, resolve a real accessible name for each, stamp a
# fresh ref, and return the list. Doing this per-element from Python would
# be one round-trip per element (hundreds per page).
_SNAPSHOT_JS = """
(maxElements) => {
  document.querySelectorAll('[data-agent-ref]').forEach(el => el.removeAttribute('data-agent-ref'));

  const SELECTOR = [
    'button', 'a[href]', 'input', 'select', 'textarea',
    '[role="button"]', '[role="link"]', '[role="tab"]', '[role="checkbox"]',
    '[role="radio"]', '[role="combobox"]', '[role="textbox"]', '[role="switch"]',
    '[role="menuitem"]', '[role="option"]', '[contenteditable="true"]'
  ].join(', ');

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  };

  const textOf = (el) => ((el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' '));

  const accName = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria && aria.trim()) return aria.trim();

    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      const parts = labelledBy.split(/\\s+/)
        .map(id => document.getElementById(id))
        .filter(Boolean).map(textOf).filter(Boolean);
      if (parts.length) return parts.join(' ');
    }

    if (el.id) {
      try {
        const lab = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (lab) { const t = textOf(lab); if (t) return t; }
      } catch (e) { /* invalid id for selector -- fall through */ }
    }

    const wrappingLabel = el.closest('label');
    if (wrappingLabel) { const t = textOf(wrappingLabel); if (t) return t; }

    for (const attr of ['placeholder', 'title', 'name', 'alt']) {
      const v = el.getAttribute(attr);
      if (v && v.trim()) return v.trim();
    }

    const own = textOf(el);
    if (own) return own;

    // Icon-only controls: the meaning lives in a child <img alt> / <svg><title>.
    const icon = el.querySelector('img[alt], svg > title');
    if (icon) {
      const t = (icon.getAttribute ? icon.getAttribute('alt') : null) || icon.textContent || '';
      if (t.trim()) return t.trim();
    }

    // Radios/checkboxes/fields whose visible label is a sibling text node
    // rather than a real <label> -- common in component libraries.
    const siblingText = (start, dir) => {
      let node = start;
      for (let hops = 0; hops < 3 && node; hops++) {
        node = dir === 'next' ? node.nextSibling : node.previousSibling;
        if (!node) break;
        const t = (node.textContent || '').trim().replace(/\\s+/g, ' ');
        if (t && t.length <= 60) return t;
      }
      return '';
    };
    return siblingText(el, 'next') || siblingText(el, 'prev') || '';
  };

  const roleOf = (el) => {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === 'button') return 'button';
    if (tag === 'a') return 'link';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      const t = (el.getAttribute('type') || 'text').toLowerCase();
      if (t === 'checkbox') return 'checkbox';
      if (t === 'radio') return 'radio';
      if (t === 'submit' || t === 'button' || t === 'reset') return 'button';
      return 'textbox';
    }
    return tag;
  };

  const out = [];
  let counter = 0;
  const all = Array.from(document.querySelectorAll(SELECTOR));
  for (const el of all) {
    if (out.length >= maxElements) break;
    if (!isVisible(el)) continue;

    const ref = 'ref_' + counter;
    counter += 1;
    el.setAttribute('data-agent-ref', ref);

    const isFormField = ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName);
    const isSecret = (el.getAttribute('type') || '').toLowerCase() === 'password';

    out.push({
      ref: ref,
      role: roleOf(el),
      name: accName(el).slice(0, 120),
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      placeholder: el.getAttribute('placeholder') || '',
      value: (isFormField && !isSecret) ? String(el.value || '').slice(0, 60) : '',
      enabled: !el.disabled,
    });
  }
  return out;
}
"""


async def settle(page: Page, network_idle_timeout: int = 4000, animation_ms: int = 350):
    """Wait for the page to stop changing before reading or photographing it.

    The previous implementation's only wait was a flat 400ms, so SPA route
    changes and async data loads were routinely captured mid-render. Note
    this app keeps persistent background connections open, so "networkidle"
    often never fires -- it's attempted briefly and its timeout is expected,
    not an error.
    """
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    try:
        await page.wait_for_load_state("networkidle", timeout=network_idle_timeout)
    except Exception:
        pass
    try:
        await page.wait_for_timeout(animation_ms)
    except Exception:
        pass


async def screenshot_b64(page: Page) -> str:
    png_bytes = await page.screenshot(type="png")
    return base64.b64encode(png_bytes).decode("ascii")


def fingerprint(aria_tree: str) -> str:
    """Stable identity for "which screen is this".

    Two readings of the same screen hash the same, so callers can tell a real
    state change from a re-render. Used by the human recorder to avoid
    capturing duplicates, and by the agent loop to verify that an action
    actually did something (see agent_loop.py) -- a far cheaper check than
    asking a vision model whether the page moved.
    """
    normalized = _VOLATILE.sub("", aria_tree or "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return hashlib.sha1(normalized.encode("utf-8", "replace")).hexdigest()


def screen_label(snapshot: Dict[str, Any]) -> str:
    """A short human-readable name for a captured screen, from whatever the
    page makes available -- used as a section heading in the generated manual
    and when matching screens to an existing manual's sections."""
    tree = snapshot.get("aria_tree") or ""

    for line in tree.splitlines():
        m = re.match(r'\s*-\s*heading "([^"]+)"', line)
        if m:
            return m.group(1)[:80]

    # Landmark names ("Flight search form", "Passenger information") describe
    # a screen far better than a page title that never changes in an SPA.
    landmarks = re.findall(r'-\s*(?:main|region|form|dialog)\s+"([^"]+)"', tree)
    generic = {"notifications", "active order tab"}
    for name in landmarks:
        if name.strip().lower() not in generic and "alt+" not in name.lower():
            return name[:80]

    for e in snapshot.get("elements", []):
        if e.get("role") == "tab" and e.get("name"):
            return e["name"][:80]

    return (snapshot.get("title") or snapshot.get("url", ""))[:80]


async def snapshot(
    page: Page,
    max_elements: int = 120,
    include_html: bool = True,
    aria_max_chars: int = 6000,
) -> Dict[str, Any]:
    """
    Capture everything the navigation LLM needs to decide its next action,
    and stamp every interactive element with a stable ref it can address.

    Returns {url, title, screenshot_b64, aria_tree, elements, html}.
    `elements` entries carry a `ref` that act() resolves directly, so the
    model's choice and the performed action can't diverge.
    """
    try:
        elements = await page.evaluate(_SNAPSHOT_JS, max_elements)
    except Exception:
        elements = []

    aria_tree = ""
    try:
        aria_tree = await page.locator("body").aria_snapshot()
        if len(aria_tree) > aria_max_chars:
            aria_tree = aria_tree[:aria_max_chars] + "\n... (truncated)"
    except Exception:
        pass

    html = ""
    if include_html:
        try:
            html = await page.content()
        except Exception:
            pass

    try:
        title = await page.title()
    except Exception:
        title = ""

    return {
        "url": page.url,
        "title": title,
        "screenshot_b64": await screenshot_b64(page),
        "aria_tree": aria_tree,
        "elements": elements,
        "html": html,
    }


async def act(page: Page, action: Dict[str, Any], timeout: int = 5000) -> Dict[str, Any]:
    """
    Perform one action against a ref from the last snapshot.

    Returns {"ok": bool, "error": str}. The error string carries the real
    Playwright failure text (timeout vs. not found vs. intercepted) --
    the previous version collapsed every failure to a bare False, so the
    model had no way to tell what went wrong and kept retrying the same
    losing move.
    """
    kind = (action.get("action") or "").lower()
    ref = action.get("ref") or ""
    value = action.get("value") or ""

    if kind == "goto":
        try:
            await page.goto(value, wait_until="domcontentloaded", timeout=20000)
            await settle(page)
            return {"ok": True, "error": ""}
        except Exception as e:
            return {"ok": False, "error": f"goto failed: {e}"}

    if not ref:
        return {"ok": False, "error": f"action '{kind}' requires a ref, none given"}

    locator = page.locator(f'[{REF_ATTR}="{ref}"]')

    try:
        if await locator.count() == 0:
            return {"ok": False, "error": f"{ref} no longer exists on the page (it may have re-rendered)"}
    except Exception as e:
        return {"ok": False, "error": f"could not resolve {ref}: {e}"}

    try:
        if kind == "click":
            await locator.click(timeout=timeout)
        elif kind == "fill":
            await locator.fill(value, timeout=timeout)
        elif kind == "select":
            await locator.select_option(label=value, timeout=timeout)
        elif kind == "press":
            await locator.press(value or "Enter", timeout=timeout)
        elif kind == "check":
            await locator.check(timeout=timeout)
        else:
            return {"ok": False, "error": f"unsupported action '{kind}'"}
    except Exception as e:
        # Playwright's messages are long; the first line names the failure.
        first_line = str(e).strip().split("\n")[0]
        return {"ok": False, "error": f"{kind} on {ref} failed: {first_line}"}

    await settle(page)
    return {"ok": True, "error": ""}


async def login(page: Page, name: str, email: str, office: str, role: str = "Agent") -> Dict[str, Any]:
    """Fill the Amadeus Nevio 'Simple Auth' sign-in form and submit.
    Confirmed manually against the live UAT app: a no-password form
    (Name/Email/Office/Role) that accepts dummy data with no validation."""
    try:
        await page.get_by_role("textbox", name="Name").fill(name)
        await page.get_by_role("textbox", name="Email").fill(email)
        await page.get_by_role("textbox", name="Office").fill(office)
        await page.get_by_label("Role").select_option(role)
        await page.get_by_role("button", name="Sign in with Simple Auth").click()
    except Exception as e:
        return {"ok": False, "error": f"login form interaction failed: {str(e).strip().splitlines()[0]}"}

    # This SPA keeps persistent background connections open, so "networkidle"
    # never resolves -- wait for a known post-login element instead.
    try:
        await page.get_by_role("button", name="Create Order - Start new booking").wait_for(timeout=20000)
    except Exception:
        await page.wait_for_timeout(3000)

    await settle(page)
    return {"ok": True, "error": ""}
