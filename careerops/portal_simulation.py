"""Offline browser fixture only; no external URL, credentials or submit method."""
from dataclasses import dataclass

@dataclass(frozen=True)
class PortalResult:
    status: str
    reason: str
    filled_fields: tuple[str,...]=()
    applications_sent: int=0

# Synthetic mappings only. Real provider selectors require individual qualification.
FIXTURE_FIELDS={
    "generic":("name","email","cv"),
    "greenhouse":("candidate_name","candidate_email","resume"),
    "lever":("full_name","contact_email","resume_file"),
}
def run_fixture(*,scenario="normal",provider="generic",simulation=False,emergency_stop=True):
    if simulation is not True or emergency_stop is not False:
        return PortalResult("ACTION_REQUIRED","simulation disabled")
    if provider not in FIXTURE_FIELDS:
        return PortalResult("ACTION_REQUIRED","unsupported fixture provider")
    if scenario not in {"normal","captcha","mfa","unknown","network","consent","hidden","disabled","select","duplicate","wrong_type","readonly"}:
        raise ValueError("Unknown synthetic fixture")
    from playwright.sync_api import sync_playwright
    n,e,f=FIXTURE_FIELDS[provider]
    extras={
      "normal":"","captcha":'<div data-blocker="captcha">CAPTCHA</div>',
      "mfa":'<div data-blocker="mfa">MFA</div>',
      "unknown":'<label>Unknown required question<input name="unknown" required></label>',
      "network":'<img src="https://blocked.example.invalid/pixel">',
      "consent":'<label>Accept terms<input type="checkbox" name="consent" required></label>',
      "hidden":'<input name="hidden-question" required style="display:none">',
      "disabled":'<input name="disabled-question" required disabled>',
      "select":'<select name="work_authorization" required><option value="">Choose</option></select>',
      "duplicate":f'<input name="{n}" required>',
      "wrong_type":"",
      "readonly":"",
    }
    html=f'<form><label>Name<input name="{n}" required></label><label>Email<input name="{e}" required type="email"></label><label>CV<input name="{f}" required type="file"></label>'+extras[scenario]+'<button type="submit">Submit</button></form>'
    if scenario=="wrong_type":
        html=html.replace(f'name="{e}" required type="email"',f'name="{e}" required type="password"')
    if scenario=="readonly":
        html=html.replace(f'name="{n}" required',f'name="{n}" required readonly')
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
                required=page.locator("input[required],select[required],textarea[required]").evaluate_all("(nodes) => nodes.map(n => n.name)")
                if set(required)!={n,e,f} or len(required)!=3:
                    return PortalResult("ACTION_REQUIRED","unknown required field")
                selectors=[page.locator(f'input[name="{field}"]') for field in (n,e,f)]
                if any(loc.count()!=1 or not loc.is_visible() or not loc.is_enabled() for loc in selectors):
                    return PortalResult("ACTION_REQUIRED","field unavailable")
                expected_types=("text","email","file")
                if any(loc.evaluate("(node) => node.type")!=expected
                       for loc,expected in zip(selectors,expected_types)):
                    return PortalResult("ACTION_REQUIRED","unexpected field type")
                if any(not loc.is_editable() for loc in selectors[:2]):
                    return PortalResult("ACTION_REQUIRED","field not editable")
                # Observe local submission attempts, including events triggered by
                # field changes. The fixture never authorizes or invokes submit.
                page.evaluate("""() => {
                    window.fixtureSubmitAttempts = 0;
                    document.addEventListener('submit', event => {
                        window.fixtureSubmitAttempts++;
                        event.preventDefault();
                    }, true);
                }""")
                selectors[0].fill("Candidate Fixture")
                selectors[1].fill("fixture@example.invalid")
                selectors[2].set_input_files({"name":"cv-fixture.pdf","mimeType":"application/pdf","buffer":b"%PDF-1.4 synthetic fixture"})
                if blocked:
                    return PortalResult("ACTION_REQUIRED","network request blocked")
                if page.evaluate("window.fixtureSubmitAttempts")!=0:
                    return PortalResult("ACTION_REQUIRED","unexpected submit event")
                if selectors[2].evaluate("(node) => node.files.length === 1 && node.files[0].name === 'cv-fixture.pdf'") is not True:
                    return PortalResult("ACTION_REQUIRED","attachment not verified")
                # No click on submit, no page navigation, no provider evidence.
                assert selectors[0].input_value()=="Candidate Fixture"
                assert selectors[1].input_value()=="fixture@example.invalid"
                return PortalResult("PREVIEW_ONLY","human review required",("name","email","cv"))
            finally:
                context.close()
        finally:
            browser.close()
