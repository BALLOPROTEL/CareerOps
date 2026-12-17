"""Offline browser fixture only; no external URL, credentials or submit method."""
from dataclasses import dataclass
from hashlib import sha256
from html import escape

@dataclass(frozen=True)
class PortalResult:
    status: str
    reason: str
    filled_fields: tuple[str,...]=()
    applications_sent: int=0

def run_fixture(*,scenario="normal",simulation=False,emergency_stop=True):
    if simulation is not True or emergency_stop is not False:
        return PortalResult("ACTION_REQUIRED","simulation disabled")
    if scenario not in {"normal","captcha","mfa","unknown","network"}:
        raise ValueError("Unknown synthetic fixture")
    from playwright.sync_api import sync_playwright
    extras={"normal":"","captcha":'<div data-blocker="captcha">CAPTCHA</div>',"mfa":'<div data-blocker="mfa">MFA</div>',"unknown":'<label>Unknown required question<input name="unknown" required></label>',"network":'<img src="https://blocked.example.invalid/pixel">'}
    html='<form><label>Name<input name="name" required></label><label>Email<input name="email" required type="email"></label><label>CV<input name="cv" required type="file"></label>'+extras[scenario]+'<button type="submit">Submit</button></form>'
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        try:
            context=browser.new_context(offline=True,service_workers="block",accept_downloads=False)
            try:
                blocked=[]
                def deny(route):
                    blocked.append(True)
                    route.abort()
                context.route("**/*",deny)
                page=context.new_page()
                page.set_default_timeout(5000)
                page.set_content(html,wait_until="load")
                if blocked or scenario=="network":
                    return PortalResult("ACTION_REQUIRED","network request blocked")
                if page.locator("[data-blocker]").count():
                    return PortalResult("ACTION_REQUIRED",page.locator("[data-blocker]").first.get_attribute("data-blocker"))
                required=page.locator("input[required]").evaluate_all("(nodes) => nodes.map(n => n.name)")
                if set(required)!={"name","email","cv"} or len(required)!=3:
                    return PortalResult("ACTION_REQUIRED","unknown required field")
                page.locator('input[name="name"]').fill("Candidate Fixture")
                page.locator('input[name="email"]').fill("fixture@example.invalid")
                page.locator('input[name="cv"]').set_input_files({"name":"cv-fixture.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4 synthetic fixture"})
                if blocked:
                    return PortalResult("ACTION_REQUIRED","network request blocked")
                # No click on submit, no page navigation, no provider evidence.
                assert page.locator('input[name="name"]').input_value()=="Candidate Fixture"
                assert page.locator('input[name="email"]').input_value()=="fixture@example.invalid"
                return PortalResult("PREVIEW_ONLY","human review required",("name","email","cv"))
            finally:
                context.close()
        finally:
            browser.close()
