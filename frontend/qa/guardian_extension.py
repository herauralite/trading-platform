"""Unpacked, status-only Guardian for reserved QA hosts and a disposable Chrome profile."""
import json
from pathlib import Path
import re

PAIR_SITE = "https://guardian.talitrade.test"
TICKET = "https://ticket.test"
API = "https://guardian-api.talitrade.test"


def section(source, start, end):
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError("Review changed Guardian worker boundaries")
    return source[source.index(start):source.index(end, source.index(start))]


def assemble(source: Path, endpoint=API):
    # Only the test server may select an ephemeral loopback port.
    if endpoint == API:
        permission = API + "/*"
    else:
        match = re.fullmatch(r"http://127\.0\.0\.1:([1-9]\d{3,4})", endpoint)
        if not match or not 1024 <= int(match[1]) <= 65535:
            raise ValueError("Reserved QA status origin required")
        permission = "http://127.0.0.1/*"
    manifest = {
        "manifest_version": 3, "name": "Guardian QA · Synthetic only", "version": "1.0",
        "permissions": ["storage"], "host_permissions": [permission],
        "externally_connectable": {"matches": [PAIR_SITE + "/app"]},
        # The same frame coverage as the shipped manifest.
        "content_scripts": [{**json.loads((source / "manifest.json").read_text(encoding="utf8"))["content_scripts"][0],
                             "matches": [TICKET + "/*"]}],
        "background": {"service_worker": "background.js"},
        "action": {"default_popup": "popup.html"},
        "content_security_policy": {"extension_pages":
            f"script-src 'self'; object-src 'none'; connect-src {endpoint}"},
    }
    # Reuse the reviewed pairing and state handlers. Omit all ingestion, session
    # storage, legacy account scraping and general API relay code.
    bg = (source / "background.js").read_text(encoding="utf8")
    pair = section(bg, "chrome.runtime.onMessageExternal.addListener", "  if (type === 'TALI_SET_UID')")
    read = section(bg, "chrome.runtime.onMessage.addListener", "  if (!message || message.type !== 'TALI_API')")
    sender = section(bg, "function taliSenderAllowed(", "async function taliStoredCredential(")
    state = bg[bg.index("// The browser has no trading permissions."):]
    worker = (f"const TALI_API_BASE = '{endpoint}', TALI_CONTENT_ORIGIN = '{TICKET}';\n"
              + pair.replace("www.talitrade.com", PAIR_SITE[8:]) + "  return false\n});\n"
              + sender + read + "  return false\n});\n" + state)
    files = {name: (source / name).read_text(encoding="utf8")
             for name in ("entry-guard.js", "popup.html", "popup.js")}
    files["popup.html"] = files["popup.html"].replace("TaliTrade Monitor", "Guardian QA · Synthetic only").replace(
        "Monitoring active...", "Checking test pairing…")
    files["popup.js"] = files["popup.js"].replace("in FundingPips", "on the test ticket")
    files.update({"background.js": worker, "manifest.json": json.dumps(manifest, indent=2)})
    combined = "\n".join(files.values())
    if (any(m in combined for m in ("fundingpips.com", "talitrade.com", "TALI_API'", "TALI_SET_",
                                    "tali_session", "tali_ingest", "taliRelay", "content.js"))
            or combined.count("fetch(") != 1 or "method:'GET'" not in worker
            or "fetch(TALI_API_BASE+'/guardian-pro/entry/browser/state'" not in worker):
        raise ValueError("Review changed QA extension capabilities")
    return files
