"""In-memory QA workspace. No deploy, listener, injected sessions or runtime overrides."""
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "revision-2-1"
SITE = "https://guardian.talitrade.test"
API = "https://guardian-api.talitrade.test"
BOT = "TaliTradeQAStubBot"
ASSETS = ("workspace-data.js", "entry-data.js", "protection.js", "membership.js", "review-data.js", "visual-data.js")


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Unexpected workspace build marker")
    return source.replace(old, new)


def assemble():
    """Return only workspace assets. Changing these pins requires source review."""
    assets = {name: (SOURCE / name).read_text(encoding="utf8") for name in ASSETS}
    html = (SOURCE / "index.html").read_text(encoding="utf8")
    html = once(html, "connect-src 'self' https://api.talitrade.com;", f"connect-src 'self' {API};")
    html = once(html, "const API_BASE='https://api.talitrade.com';", f"const API_BASE='{API}';")
    html = once(html, "<title>TaliTrade · Workspace</title>", "<title>TaliTrade QA · Synthetic only</title>")
    html = once(html, "<body>", '<body><aside role="note">QA · Synthetic data only. Never enter a real key.</aside>')
    html = html.replace("tali_session_token_v1", "guardian_qa_session_v1")
    # The QA frontend accepts only its own named test widget. No OIDC or Mini App exchanges.
    html = once(html, "async function restoreEntry(){",
                """async function restoreEntry(){
  if(telegramLaunch.recognized || new URLSearchParams(location.hash.slice(1)).has('id_token')){
    history.replaceState(null,'',location.pathname);
    showSignInRequired();
    return;
  }""")
    entry = once(assets["entry-data.js"], "const origin='https://www.talitrade.com';", f"const origin='{SITE}';")
    entry = once(entry, "c?.canonicalLoginDomain!=='www.talitrade.com'",
                 f"c?.canonicalLoginDomain!=='{SITE.removeprefix('https://')}'||c.authMode!=='legacy_widget'||c.botUsername!=='{BOT}'")
    assets.update({"index.html": html, "entry-data.js": entry})
    for data in assets.values():
        if any(marker in data for marker in ("www.talitrade.com", "api.talitrade.com", "tali_session_token_v1")):
            raise ValueError("Production reference in QA workspace")
    return assets
