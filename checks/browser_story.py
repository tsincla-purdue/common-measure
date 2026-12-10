"""Exercise the actual pilot through Chromium against a disposable seeded instance."""
from concurrent.futures import ThreadPoolExecutor
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Barrier
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MANAGE = [sys.executable, str(ROOT / "manage.py")]
PASSWORD = "chord-demo-2026"

WORKSHOP_NOTE = r"""Set \(x=z-a\) and \(y=z-b\). Clearing fractions gives
\[
  \left(\frac{1-q}{x}+\frac{q}{y}\right)^{-1}
  = \frac{xy}{(1-q)y+qx}
  = \frac{xy}{z-c_{1-q}}.
\]
Symmetry of \(\nu\) now permits the substitution \(q\mapsto 1-q\)."""


def sign_in(browser, url, user, **options):
    page = browser.new_page(**options)
    page.set_default_timeout(6000)
    page.goto(url + "/account/login/")
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()
    return page


def open_deposit_section(page, key):
    section = page.locator(f'[data-deposit-section="{key}"]')
    if section.get_attribute("open") is None:
        section.locator("summary").click()
    return section


def deposit(page, *, title, creator, filename, related=None, note="", multi_file=False):
    kind = page.get_by_label(re.compile(r"^Kind:?$"))
    is_lean = filename.endswith(".lean")
    if kind.count():
        kind.select_option("lean" if is_lean else "note")
    page.get_by_label(re.compile(r"^Title:?$")).fill(title)
    page.get_by_label("Creators").fill(creator)
    page.get_by_label("Explanation", exact=False).fill("Local acceptance story contribution.")
    page.get_by_label("Rights statement").fill("Fictional acceptance material.")
    if not is_lean:
        page.get_by_label("I have authorization", exact=False).check()
    if note:
        page.get_by_label("Change note").fill(note)
    passage = page.get_by_label("Passages (optional)")
    if not passage.is_visible():
        page.locator(".deposit-passage summary").click()
    passage.select_option(["chord-cauchy"])
    if related:
        open_deposit_section(page, "sources")
        page.get_by_label("Related exact version").select_option(label=related)
        page.get_by_label("Relationship").select_option("formalizes")
        expect(page.locator('[data-deposit-section="formalization"]')).to_have_attribute("open", "")
        page.get_by_label("Stated theorem or scope").fill("Definition of the affine chord over rationals.")
        page.get_by_label("Known gaps").fill("No transform theorem.")
    open_deposit_section(page, "files")
    upload = page.locator("[data-files]")
    example = ROOT / "examples" / filename
    if multi_file:
        toggle = page.get_by_role("button", name="Switch to folder selection")
        toggle.click()
        expect(upload).to_have_attribute("webkitdirectory", "")
        page.get_by_role("button", name="Switch to individual files").click()
        upload.set_input_files([
            {"name": filename, "mimeType": "text/plain", "buffer": example.read_bytes()},
            {"name": "scope.txt", "mimeType": "text/plain", "buffer": b"Fictional explanation scope."},
        ])
        page.locator("[data-paths]").fill(f"manuscript/{filename}\nnotes/scope.txt")
    else:
        upload.set_input_files(str(example))
    page.get_by_role("button", name="Append version" if "/artifact/" in page.url else "Deposit contribution").click()
    expect(page.get_by_role("heading", name=title)).to_be_visible()
    if multi_file:
        expect(page.get_by_role("link", name="notes/scope.txt", exact=True)).to_be_visible()
    return page.url


def appointment(page, url, change, username="demo-moderator", role="moderator"):
    page.goto(url + "/p/tjsm/board/")
    page.get_by_label("Account username").fill(username)
    page.get_by_label("Role").select_option(role)
    page.get_by_label(re.compile(r"^Change:?$")).select_option(change)
    page.get_by_label("Reason").fill("Fictional browser acceptance run.")
    page.get_by_label("Confirm appointment change").check()
    page.get_by_role("button", name="Save appointment change").click()
    expect(page.get_by_text(f"appointment-{change} · {role} · {username}")).to_be_visible()


def tab_to(page, locator):
    for _ in range(60):
        if locator.evaluate("(element) => document.activeElement === element"):
            return
        page.keyboard.press("Tab")
    raise AssertionError("Expected link was not reachable with Tab.")


def keyboard_activate(page, locator):
    tab_to(page, locator)
    page.keyboard.press("Enter")


def keyboard_text(page, label, value):
    tab_to(page, page.get_by_label(label))
    page.keyboard.insert_text(value)


def check_workshop_math(page, layout, screenshot_dir=None):
    explanation = page.locator(".workshop-explanation")
    expect(explanation.locator('[data-math="inline"] math')).to_have_count(4)
    equation = explanation.locator('[data-math="display"]')
    expect(equation.locator('math[display="block"]')).to_have_count(1)
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert equation.evaluate("(element) => getComputedStyle(element).overflowX === 'auto'")
    if screenshot_dir:
        page.screenshot(path=str(screenshot_dir / f"workshop-note-{layout}.png"), full_page=True)
    if layout == "narrow":
        assert equation.evaluate("(element) => element.scrollWidth > element.clientWidth")
        expect(equation).to_have_attribute("aria-label", "Scrollable equation")
        tab_to(page, equation)
        page.keyboard.press("ArrowRight")
        page.wait_for_function("(element) => element.scrollLeft > 0", arg=equation.element_handle())


def append_workshop_note(page):
    v1 = page.url
    page.get_by_role("link", name="Append version").click()
    field = page.get_by_label("Explanation")
    expect(field).to_have_value(WORKSHOP_NOTE)
    malformed = WORKSHOP_NOTE + r" \[\frac{1}{missing\]"
    field.fill(malformed)
    page.get_by_role("button", name="Append version").click()
    expect(page.get_by_text("Explanation contains unrenderable display math", exact=False)).to_be_visible()
    expect(field).to_have_value(malformed)

    field.fill(WORKSHOP_NOTE + "\n\n" + r'Revision two. <img src=x> \(\href{javascript:alert(1)}{link}\)')
    page.get_by_label("Change note").fill("Add a fictional version note.")
    page.get_by_role("button", name="Append version").click()
    assert page.url.endswith("/v/2/")
    explanation = page.locator(".workshop-explanation")
    expect(explanation).to_contain_text("Revision two. <img src=x>")
    expect(explanation.locator('[data-math="inline"] math')).to_have_count(5)
    expect(explanation.locator("img, a[href^='javascript:']")).to_have_count(0)
    page.goto(v1)
    expect(explanation.locator('[data-math="display"] math')).to_have_count(1)
    expect(explanation).not_to_contain_text("Revision two.")


def run_short_notes(browser, url):
    form_screenshots = os.environ.get("CM_FORM_SCREENSHOTS")
    note_screenshots = os.environ.get("CM_NOTE_SCREENSHOTS")
    for directory in (form_screenshots, note_screenshots):
        if directory:
            Path(directory).mkdir(parents=True, exist_ok=True)
    for layout, width, height in [("desktop", 1280, 920), ("narrow", 375, 812)]:
        for entry in ("lemma", "workshop"):
            page = sign_in(browser, url, "demo-author", viewport={"width": width, "height": height})
            if entry == "lemma":
                keyboard_activate(page, page.locator("#chord-cauchy").get_by_role("link", name="Workshop"))
            else:
                project_nav = page.get_by_role("navigation", name="Project", exact=True)
                keyboard_activate(page, project_nav.get_by_role("link", name="Workshop"))
            keyboard_activate(page, page.get_by_role("link", name="Deposit contribution"))
            expect(page.locator("[data-deposit-form]")).to_be_visible()
            if entry == "lemma":
                expect(page.locator(".deposit-passage summary")).to_contain_text("Two measures on one chord")
                expect(page.get_by_label("Passages (optional)")).not_to_be_visible()
            else:
                expect(page.get_by_label("Passages (optional)")).to_be_visible()
                tab_to(page, page.get_by_label("Passages (optional)"))
                page.keyboard.press("Home")
                expect(page.get_by_label("Passages (optional)")).to_have_values(["chord-cauchy"])
            expect(page.get_by_label(re.compile(r"^Kind:?$"))).to_have_value("note")
            expect(page.get_by_label("Creators")).to_have_value("Ira Reed")
            expect(page.get_by_label("I have authorization")).not_to_be_checked()
            title = "Where the symmetry enters" if entry == "lemma" else "A reflection on the chord"
            keyboard_text(page, re.compile(r"^Title:?$"), title)
            keyboard_text(page, "Explanation", WORKSHOP_NOTE)
            keyboard_text(page, "Rights statement", "Fictional note for the TJSM demo.")
            expect(page.locator("[data-deposit-form] details[open]")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            if form_screenshots and entry == "lemma":
                page.screenshot(path=str(Path(form_screenshots) / f"contribution-{layout}.png"), full_page=True)
            keyboard_activate(page, page.get_by_role("button", name="Deposit contribution"))
            expect(page.get_by_role("heading", name=title)).to_be_visible()
            expect(page.get_by_text("Creators Ira Reed · Deposited by demo-author", exact=False)).to_be_visible()
            expect(page.get_by_text("Citation only", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="chord-cauchy")).to_have_attribute("href", "/p/tjsm/#chord-cauchy")
            screenshots = Path(note_screenshots) if note_screenshots and entry == "lemma" else None
            check_workshop_math(page, layout, screenshots)
            if entry == "lemma":
                append_workshop_note(page)
            page.close()

    page = sign_in(browser, url, "demo-author", java_script_enabled=False)
    page.goto(url + "/p/tjsm/workshop/new/")
    page.get_by_label(re.compile(r"^Title:?$")).fill("Unchanged during correction")
    page.get_by_label("Explanation").fill("Independent demonstration text.")
    page.get_by_label("Rights statement").fill("Fictional note.")
    open_deposit_section(page, "files")
    page.get_by_label("Full external repository commit").fill("invalid")
    page.locator("[data-files]").set_input_files(str(ROOT / "examples" / "chord-explanation-v1.txt"))
    page.get_by_role("button", name="Deposit contribution").click()
    expect(page.get_by_text("Enter a full 40-digit hexadecimal commit.")).to_be_visible()
    expect(page.get_by_text("Select your files again", exact=False)).to_be_visible()
    expect(page.get_by_label("Explanation")).to_have_value("Independent demonstration text.")
    expect(page.get_by_label("Full external repository commit")).to_have_value("invalid")
    page.close()


def run_story(browser, url):
    narrow = browser.new_page(viewport={"width": 375, "height": 720})
    narrow.goto(url)
    expect(narrow.get_by_role("heading", level=1)).to_contain_text("The tracial joint spectral measure")
    expect(narrow.locator(".katex math").first).to_be_attached()
    assert narrow.evaluate("document.documentElement.scrollWidth === window.innerWidth")
    narrow.keyboard.press("Tab")
    expect(narrow.get_by_role("link", name="Skip to content")).to_be_focused()
    narrow.keyboard.press("Enter")
    expect(narrow.locator("main")).to_be_focused()
    lemma = narrow.locator("#chord-cauchy")
    tab_to(narrow, lemma.get_by_role("link", name="Sources", exact=True))
    narrow.keyboard.press("Enter")
    expect(narrow.get_by_role("heading", name="Related workshop contributions")).to_be_visible()
    expect(narrow.get_by_text("Where symmetry enters", exact=False)).to_be_visible()
    expect(narrow.get_by_text("Common Measure, TJSM pilot example", exact=False)).to_be_visible()
    tab_to(narrow, narrow.get_by_role("link", name="Return to passage", exact=False))
    narrow.keyboard.press("Enter")
    expect(lemma).to_be_focused()
    assert urlparse(narrow.url).fragment == "chord-cauchy"

    desktop = browser.new_page(viewport={"width": 1280, "height": 900})
    desktop.goto(url)
    desktop.locator("#chord-cauchy").get_by_role("link", name="Sources", exact=True).click()
    panel = desktop.get_by_role("dialog", name="Sources")
    expect(panel).to_be_visible()
    expect(panel.get_by_role("heading", name="Related workshop contributions")).to_be_visible()
    desktop.keyboard.press("Escape")
    expect(panel).not_to_be_visible()
    expect(desktop.locator("#chord-cauchy")).to_be_focused()

    author = sign_in(browser, url, "demo-author")
    author.locator("#chord-cauchy").get_by_role("link", name="Workshop").click()
    author.get_by_role("link", name="Deposit contribution").click()
    first = deposit(author, title="Two chord measures", creator="Ira Reed",
                    filename="chord-explanation-v1.txt", multi_file=True)
    author.get_by_role("link", name="Append version").click()
    second = deposit(author, title="Two chord measures", creator="Ira Reed",
                     filename="chord-explanation-v2.txt", note="Explain the reflection step.")
    assert first != second and first.endswith("/v/1/") and second.endswith("/v/2/")

    formalizer = sign_in(browser, url, "demo-lean")
    formalizer.goto(url + "/p/tjsm/workshop/new/")
    lean = deposit(formalizer, title="Affine chord definition", creator="Ren Fen", filename="Chord.lean",
                   related="Two chord measures · v2 · Ira Reed")
    expect(formalizer.get_by_text("No transform theorem.")).to_be_visible()
    expect(formalizer.get_by_role("link", name="Related version 2", exact=False)).to_have_attribute(
        "href", urlparse(second).path
    )

    author.goto(url + "/p/tjsm/at/chord-cauchy/suggest/")
    author.get_by_role("link", name="Propose a replacement").click()
    original = author.get_by_label("Passage text").input_value()
    replacement = original + "\n\n" + (ROOT / "examples/chord-explanation-v2.txt").read_text().strip()
    author.get_by_label("Passage text").fill(replacement)
    author.get_by_label(re.compile(r"^Explanation:?$")).fill("Explain how symmetry interchanges the chord parameters.")
    author.get_by_label("Exact evidence version 1").select_option(label="Two chord measures · v2 · Ira Reed")
    author.get_by_label("Use of evidence 1").select_option("adaptation")
    author.get_by_role("button", name="Preview", exact=True).click()
    expect(author.locator("#preview-chord-cauchy")).to_contain_text("Clearing fractions")
    author.get_by_role("button", name="Submit revision").click()
    proposal = author.url

    reviewer = sign_in(browser, url, "demo-reviewer")
    reviewer.goto(proposal)
    reviewer.get_by_role("link", name="Record mathematical review").click()
    expect(reviewer.locator("pre")).to_contain_text("Clearing fractions")
    reviewer.get_by_label("Rationale").fill("Fictional review: the denominator and the reflection are explicit.")
    reviewer.get_by_role("button", name="Record review").click()
    expect(reviewer.get_by_text("Fictional review:", exact=False)).to_be_visible()

    author.goto(second)
    author.get_by_role("link", name="Append version").click()
    third = deposit(author, title="Two chord measures", creator="Ira Reed",
                    filename="chord-explanation-v3.txt", note="Add the point-chord case.")
    assert third.endswith("/v/3/")
    reviewer.reload()
    expect(reviewer.get_by_role("link", name="Two chord measures · v2")).to_have_attribute("href", urlparse(second).path)
    expect(reviewer.get_by_text("Fictional review:", exact=False)).to_be_visible()

    editor = sign_in(browser, url, "demo-editor")
    editor.goto(proposal)
    editor.get_by_role("link", name="Make editorial decision").click()
    editor.get_by_label("Reason").fill("Integrate the explanation from the pinned second version.")
    editor.get_by_role("button", name="Preview integration or record decision").click()
    expect(editor.locator("#preview-chord-cauchy")).to_contain_text("Integrated by: Ari Lark")
    editor.get_by_role("button", name="Integrate previewed revision").click()
    expect(editor.locator("#chord-cauchy")).to_contain_text("Ira Reed · v2")
    expect(editor.locator("#chord-cauchy")).to_contain_text("Integrated by: Ari Lark")
    editor.get_by_role("link", name="Preview release").click()
    editor.get_by_label("Release identifier").fill("0.1")
    editor.get_by_label("Freeze this edition and its manifest").check()
    editor.get_by_role("button", name="Publish local release").click()
    released = editor.url
    assert released.endswith("/release/0.1/")
    old_response = editor.request.get(released + "manifest.json")
    assert old_response.ok
    frozen = old_response.json()
    assert frozen["numbering"]["chord-cauchy"] == "Lemma 1"
    assert frozen["references"]["chord-cauchy"]["uniform-cauchy"] == "Equation 1"

    editor.locator("#chord-cauchy").get_by_role("link", name="Live passage").click()
    editor.locator("#chord-cauchy").get_by_role("link", name="Edit", exact=True).click()
    live_change = "Live editorial clarification. " + r'<img onerror="alert(1)"> \(\href{javascript:alert(1)}{link}\)'
    editor.get_by_label("Passage text").fill(replacement + "\n\n" + live_change)
    editor.get_by_label("Change summary").fill("Record a live-only clarification.")
    editor.get_by_role("button", name="Save edition revision").click()
    expect(editor.locator("#chord-cauchy")).to_contain_text("Live editorial clarification.")
    expect(editor.locator("#chord-cauchy .katex").last).to_be_attached()
    expect(editor.locator("#chord-cauchy img, #chord-cauchy a[href^='javascript:']")).to_have_count(0)
    editor.locator("#chord-cauchy").get_by_role("link", name="Passage in 0.1").click()
    expect(editor.locator("#chord-cauchy")).to_contain_text("Clearing fractions")
    expect(editor.locator("#chord-cauchy")).not_to_contain_text("Live editorial clarification.")
    assert editor.request.get(released + "manifest.json").json() == frozen
    formalizer.goto(lean)
    expect(formalizer.get_by_role("link", name="Chord.lean", exact=True)).to_be_visible()

    director = sign_in(browser, url, "demo-director")
    moderator = sign_in(browser, url, "demo-moderator")
    author.goto(second)
    author.get_by_label(re.compile(r"^Comment:?$")).fill("Fictional abusive comment for the moderation test.")
    author.get_by_role("button", name="Post comment").click()
    author.get_by_role("link", name="Report comment").click()
    author.get_by_label("Reason").fill("Private browser test report.")
    author.get_by_role("button", name="Send private report").click()
    appointment(director, url, "grant")
    moderator.goto(url + "/p/tjsm/moderation/")
    expect(moderator.get_by_text("Private browser test report.")).to_be_visible()
    moderator.get_by_role("link", name="Resolve report").click()
    moderator.get_by_label("Reason").fill("Reviewed the fictional report.")
    moderator.get_by_role("button", name="Resolve report").click()
    moderator.goto(second)
    moderator.get_by_role("link", name="Hide comment").click()
    moderation_url = moderator.url
    moderator.get_by_label("Reason").fill("Remove test abuse from public discussion.")
    moderator.get_by_role("button", name="Hide").click()
    author.reload()
    expect(author.get_by_text("Comment hidden by moderation.")).to_be_visible()
    expect(author.get_by_text("Remove test abuse", exact=False)).to_have_count(0)
    moderator.get_by_role("link", name="Restore comment").click()
    moderator.get_by_label("Reason").fill("Restore the fictional test comment.")
    moderator.get_by_role("button", name="Restore").click()
    expect(moderator.get_by_text("Fictional abusive comment", exact=False)).to_be_visible()
    appointment(director, url, "revoke")
    assert moderator.goto(moderation_url).status == 403
    assert editor.request.get(released + "manifest.json").json() == frozen

    return editor, released, frozen, lean, second, proposal


def parallel_posts(pages_and_fields):
    requests = []
    for page, fields in pages_and_fields:
        cookies = "; ".join(f"{cookie['name']}={cookie['value']}" for cookie in page.context.cookies())
        csrf = page.locator("input[name=csrfmiddlewaretoken]").last.input_value()
        requests.append(Request(
            page.url, data=urlencode({**fields, "csrfmiddlewaretoken": csrf}).encode(),
            headers={"Cookie": cookies, "Content-Type": "application/x-www-form-urlencoded"},
        ))
    barrier = Barrier(len(requests))

    def send(request):
        barrier.wait(timeout=5)
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, response.url, response.read()
        except HTTPError as error:
            return error.code, error.url, error.read()

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return list(pool.map(send, requests))


def run_competing_writes(browser, url):
    director = sign_in(browser, url, "demo-director")
    appointment(director, url, "grant", "demo-other-editor", "editor")
    appointment(director, url, "grant", "demo-other-editor", "director")
    other_editor = sign_in(browser, url, "demo-other-editor")
    editor = sign_in(browser, url, "demo-editor")
    author = sign_in(browser, url, "demo-author")
    requests = []
    for number, actor in enumerate((editor, other_editor), 1):
        author.goto(url + "/p/tjsm/propose/chord-cauchy/")
        author.get_by_label("Passage text").fill(f"Competing candidate {number}.")
        author.get_by_label(re.compile(r"^Explanation:?$")).fill("Concurrency fixture.")
        author.get_by_role("button", name="Submit revision").click()
        actor.goto(author.url)
        actor.get_by_role("link", name="Make editorial decision").click()
        actor.get_by_label("Reason").fill("Concurrent editorial action.")
        actor.get_by_role("button", name="Preview integration or record decision").click()
        token = actor.locator('input[name="preview_token"]').input_value()
        requests.append((actor, {"operation": "apply", "preview_token": token}))
    results = parallel_posts(requests)
    assert sorted(code for code, _, _ in results) == [200, 409], results
    assert sum(b"Open fresh preview" in body for _, _, body in results) == 1

    requests = []
    for page, username in [(director, "demo-director"), (other_editor, "demo-other-editor")]:
        page.goto(url + "/p/tjsm/board/")
        requests.append((page, {"username": username, "role": "director", "change": "revoke",
                                "reason": "Concurrent director removal.", "confirm": "on"}))
    results = parallel_posts(requests)
    assert all(code in {200, 403} for code, _, _ in results), results
    directory = editor.request.get(url + "/p/tjsm/project/").text()
    assert sum(f"{name} · Director" in directory for name in ["Morgan Vale", "Sol Briar"]) == 1


def start_server(env, port, log):
    process = subprocess.Popen(
        [*MANAGE, "runserver", f"127.0.0.1:{port}", "--noreload"],
        cwd=ROOT, env=env, stdout=log, stderr=log,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(80):
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return process, url
        except URLError:
            if process.poll() is not None:
                break
            time.sleep(0.15)
    stop_server(process)
    raise RuntimeError("Development server did not start.")


def stop_server(process):
    process.terminate()
    process.wait(timeout=10)


def main():
    with tempfile.TemporaryDirectory(prefix="common-measure-story-") as tmp:
        state = Path(tmp) / "state"
        env = dict(os.environ, CM_STATE_DIR=str(state), CM_DEBUG="1")
        subprocess.run([*MANAGE, "migrate", "--noinput"], cwd=ROOT, env=env, check=True)
        subprocess.run([*MANAGE, "seed_demo"], cwd=ROOT, env=env, check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        log_path = Path(tmp) / "server.log"
        with log_path.open("w") as log, sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path=os.environ.get("CM_CHROMIUM", "/usr/bin/chromium"), headless=True
            )
            server, url = start_server(env, port, log)
            try:
                run_short_notes(browser, url)
                editor, release_url, frozen, lean, version, proposal = run_story(browser, url)
                stop_server(server)
                server, _ = start_server(env, port, log)
                assert editor.request.get(release_url + "manifest.json").json() == frozen
                editor.goto(lean)
                attachment = editor.get_by_role("link", name="Chord.lean", exact=True).get_attribute("href")
                assert editor.request.get(url + attachment).body() == (ROOT / "examples" / "Chord.lean").read_bytes()
                editor.goto(version)
                expect(editor.get_by_text("Fictional abusive comment", exact=False)).to_be_visible()
                editor.goto(proposal)
                expect(editor.get_by_text("Integrated · Revision 1")).to_be_visible()
                director = sign_in(browser, url, "demo-director")
                director.goto(url + "/p/tjsm/board/")
                expect(director.get_by_text("appointment-revoke · moderator · demo-moderator")).to_be_visible()
                run_competing_writes(browser, url)
                stop_server(server)
                backup = Path(tmp) / "backup.tar.gz"
                restored = Path(tmp) / "restored"
                restored.mkdir()
                subprocess.run(["tar", "-C", str(state), "-czf", str(backup), "."], check=True)
                subprocess.run(["tar", "-xzf", str(backup), "-C", str(restored)], check=True)
                restored_env = dict(env, CM_STATE_DIR=str(restored))
                subprocess.run([*MANAGE, "migrate", "--noinput"], cwd=ROOT, env=restored_env, check=True)
                server, _ = start_server(restored_env, port, log)
                assert editor.request.get(release_url + "manifest.json").json() == frozen
                assert editor.request.get(url + attachment).body() == (ROOT / "examples" / "Chord.lean").read_bytes()
            except Exception:
                print(log_path.read_text()[-10000:], file=sys.stderr)
                raise
            finally:
                if server.poll() is None:
                    stop_server(server)
                browser.close()
    print("Browser story passed: typeset Workshop notes on both layouts, disclosures, versioned editorial work, concurrent writes, restart and backup restoration.")


if __name__ == "__main__":
    main()
