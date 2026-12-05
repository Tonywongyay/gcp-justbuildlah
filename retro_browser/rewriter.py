"""HTML, CSS, and JS rewriter for seamless 2005 Wayback Machine browsing."""

from __future__ import annotations

import html
import re
from typing import Optional
from urllib.parse import quote, urljoin, urlparse

from bs4 import BeautifulSoup, Comment
from charset_normalizer import from_bytes as detect_charset

from .wayback import format_timestamp_human, normalize_2005_url, strip_wayback_wrapper

CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)(?!data:|#|about:|/asset\?|/browse\?)([^'")]+)\1\s*\)""", re.IGNORECASE)
CSS_IMPORT_BARE_RE = re.compile(
    r"""@import\s+(['"])(?!data:|#|about:|/asset\?|/browse\?)([^'"]+)\1""",
    re.IGNORECASE,
)
META_REFRESH_RE = re.compile(r"""(\d+)\s*;\s*url\s*=\s*['"]?([^'">\s]+)['"]?""", re.IGNORECASE)
META_CHARSET_RE = re.compile(rb"""charset\s*=\s*['"]?([a-zA-Z0-9._-]+)""", re.IGNORECASE)

# Classic 2005 frame-busting patterns that must not escape our browser iframe
FRAME_BUSTER_PATTERNS = [
    (re.compile(r"\btop\.location\.replace\s*\(", re.IGNORECASE), "window.location.replace("),
    (re.compile(r"\btop\.location\.href\b", re.IGNORECASE), "window.location.href"),
    (re.compile(r"\btop\.location\b", re.IGNORECASE), "window.location"),
    (re.compile(r"\bparent\.location\.replace\s*\(", re.IGNORECASE), "window.location.replace("),
    (re.compile(r"\bparent\.location\.href\b", re.IGNORECASE), "window.location.href"),
    (re.compile(r"\bparent\.location\b", re.IGNORECASE), "window.location"),
    (re.compile(r"\b(?:window\.)?top\s*!==?\s*(?:window\.)?self\b", re.IGNORECASE), "false"),
    (re.compile(r"\b(?:window\.)?self\s*!==?\s*(?:window\.)?top\b", re.IGNORECASE), "false"),
    (re.compile(r"\b(?:window\.)?parent\s*!==?\s*(?:window\.)?self\b", re.IGNORECASE), "false"),
    (re.compile(r"\b(?:window\.)?self\s*!==?\s*(?:window\.)?parent\b", re.IGNORECASE), "false"),
]


def decode_html_bytes(raw: bytes, content_type: str = "") -> str:
    """Decode legacy 2005 HTML bytes cleanly into Unicode text."""
    if not raw:
        return ""
    # 1. HTTP Content-Type charset
    m = re.search(r"charset=([a-zA-Z0-9._-]+)", content_type or "", re.IGNORECASE)
    if m:
        enc = m.group(1).strip().strip("'\"")
        try:
            return raw.decode(enc, errors="replace")
        except LookupError:
            pass
    # 2. <meta> charset in first 4KB
    m2 = META_CHARSET_RE.search(raw[:4096])
    if m2:
        enc = m2.group(1).decode("ascii", errors="ignore")
        try:
            return raw.decode(enc, errors="replace")
        except LookupError:
            pass
    # 3. charset_normalizer
    try:
        best = detect_charset(raw[:32768]).best()
        if best and best.encoding:
            return raw.decode(best.encoding, errors="replace")
    except Exception:
        pass
    # 4. UTF-8 / Windows-1252 fallback
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _is_google_home_or_search(abs_url: str) -> Optional[str]:
    """Redirect links pointing to google.com into our working 2005 Google engine."""
    try:
        p = urlparse(abs_url)
        host = (p.hostname or "").lower()
        if host in ("google.com", "www.google.com"):
            path = (p.path or "/").rstrip("/")
            if path in ("", "/index.html", "/webhp"):
                return "/google"
            if path == "/search":
                return f"/google/search?{p.query}" if p.query else "/google"
            if path in ("/imghp", "/images"):
                return f"/google/images?{p.query}" if p.query else "/google/images"
            if path == "/advanced_search":
                return "/google/advanced"
            if path == "/preferences":
                return "/google/preferences"
            if path in ("/dirhp", "/Top"):
                return "/google/directory"
            if path in ("/frghp", "/froogle"):
                return f"/google/froogle?{p.query}" if p.query else "/google/froogle"
    except Exception:
        pass
    return None


def _resolve_url(raw_ref: str, base_url: str) -> Optional[tuple[str, str]]:
    """Resolve raw href/src against base_url. Returns (clean_abs_url, fragment) or None if non-HTTP."""
    if not raw_ref:
        return None
    ref = raw_ref.strip()
    if not ref or ref.startswith("#"):
        return None
    low = ref.lower()
    if low.startswith(("javascript:", "mailto:", "data:", "about:", "tel:", "vbscript:", "blob:")):
        return None
    if ref.startswith("/web/"):
        # Unwrap relative Wayback links
        ref = strip_wayback_wrapper("https://web.archive.org" + ref)
    elif "web.archive.org/web/" in low:
        ref = strip_wayback_wrapper(ref)

    joined = urljoin(base_url, ref)
    parsed = urlparse(joined)
    if parsed.scheme not in ("http", "https"):
        return None
    frag = f"#{parsed.fragment}" if parsed.fragment else ""
    clean = normalize_2005_url(joined)
    return clean, frag


def make_browse_url(abs_url: str, ts: str, strict: bool, subframe: bool = False, frag: str = "") -> str:
    g = _is_google_home_or_search(abs_url)
    if g:
        sep = "&" if "?" in g else "?"
        return f"{g}{sep}ts={quote(ts)}&strict={'1' if strict else '0'}"
    qs = f"url={quote(abs_url, safe='')}&ts={quote(ts)}&strict={'1' if strict else '0'}"
    if subframe:
        qs += "&subframe=1"
    return f"/browse?{qs}{frag}"


def make_asset_url(abs_url: str, ts: str) -> str:
    return f"/asset?url={quote(abs_url, safe='')}&ts={quote(ts)}"


def neutralize_js(js_text: str) -> str:
    """Neutralize classic 2005 frame-busting JS so pages stay inside our browser iframe."""
    out = js_text
    for pat, repl in FRAME_BUSTER_PATTERNS:
        out = pat.sub(repl, out)
    return out


def rewrite_css(css_text: str, base_url: str, ts: str) -> str:
    """Rewrite url(...) and @import rules in CSS to route through /asset."""
    def repl_url(match: re.Match) -> str:
        ref = match.group(2).strip()
        res = _resolve_url(ref, base_url)
        if not res:
            return match.group(0)
        return f'url("{make_asset_url(res[0], ts)}")'

    def repl_import(match: re.Match) -> str:
        quote_ch = match.group(1)
        ref = match.group(2)
        res = _resolve_url(ref, base_url)
        if not res:
            return match.group(0)
        return f"@import url({quote_ch}{make_asset_url(res[0], ts)}{quote_ch})"

    # Rewrite url(...) first, then bare @import "..." so @import is never double-wrapped
    out = CSS_URL_RE.sub(repl_url, css_text)
    out = CSS_IMPORT_BARE_RE.sub(repl_import, out)
    return out


def rewrite_html(
    raw_bytes: bytes,
    content_type: str,
    page_url: str,
    resolved_ts: str,
    requested_ts: str,
    strict: bool = True,
    subframe: bool = False,
) -> tuple[str, str, str]:
    """Rewrite a 2005 Wayback HTML page. Returns (rewritten_html, extracted_title, extracted_snippet)."""
    text = decode_html_bytes(raw_bytes, content_type)
    soup = BeautifulSoup(text, "html.parser")

    # Determine effective base URL from <base href="..."> if present
    effective_base = page_url
    for base_tag in soup.find_all("base"):
        href = base_tag.get("href")
        if href:
            res = _resolve_url(href, page_url)
            if res:
                effective_base = res[0]
        base_tag.decompose()

    # Extract page title & clean text snippet for search auto-indexing
    title = ""
    if soup.title and soup.title.string:
        title = re.sub(r"\s+", " ", soup.title.string).strip()
    if not title:
        title = urlparse(page_url).hostname or page_url

    snippet = ""
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_desc and meta_desc.get("content"):
        snippet = re.sub(r"\s+", " ", str(meta_desc.get("content"))).strip()
    if not snippet:
        # Grab visible paragraph/body text cleanly
        body_el = soup.body or soup
        parts = []
        for s in body_el.stripped_strings:
            if len(s) > 18 and not s.startswith(("{", "/*", "<!--", "function ", "var ")):
                parts.append(s)
            if sum(len(p) for p in parts) > 260:
                break
        snippet = re.sub(r"\s+", " ", " ".join(parts)).strip()[:260]

    # Strip CSP metas & rewrite meta-refresh + update meta charset to utf-8
    for meta in list(soup.find_all("meta")):
        http_eq = (meta.get("http-equiv") or "").lower()
        if http_eq in ("content-security-policy", "x-frame-options"):
            meta.decompose()
            continue
        if http_eq == "content-type":
            meta["content"] = "text/html; charset=utf-8"
            continue
        if meta.get("charset"):
            meta["charset"] = "utf-8"
            continue
        if http_eq == "refresh":
            content_val = meta.get("content") or ""
            m = META_REFRESH_RE.search(content_val)
            if m:
                delay, target = m.group(1), m.group(2)
                res = _resolve_url(target, effective_base)
                if res:
                    meta["content"] = f"{delay}; url={make_browse_url(res[0], requested_ts, strict, subframe, res[1])}"

    asset_ts = resolved_ts or requested_ts

    # Rewrite navigation links: <a>, <area>
    for tag in soup.find_all(["a", "area"]):
        href = tag.get("href")
        if href:
            res = _resolve_url(href, effective_base)
            if res:
                abs_u, frag = res
                tag["data-retro-url"] = abs_u + frag
                tag["href"] = make_browse_url(abs_u, requested_ts, strict, False, frag)
        tgt = (tag.get("target") or "").lower()
        if tgt in ("_top", "_parent"):
            tag["target"] = "_self"
        elif tgt == "_blank":
            tag["data-retro-newtab"] = "1"

    # Rewrite <form> actions (bridge.js will route GET submissions cleanly)
    for form in soup.find_all("form"):
        action = form.get("action") or page_url
        res = _resolve_url(action, effective_base)
        if res:
            form["data-retro-action"] = res[0]
            g = _is_google_home_or_search(res[0])
            if g:
                form["action"] = g
            else:
                form["action"] = "/browse-form"
        tgt = (form.get("target") or "").lower()
        if tgt in ("_top", "_parent"):
            form["target"] = "_self"

    # Rewrite <frame> and <iframe>
    for fr in soup.find_all(["frame", "iframe"]):
        src = fr.get("src")
        if src:
            res = _resolve_url(src, effective_base)
            if res:
                fr["src"] = make_browse_url(res[0], requested_ts, strict, True, res[1])

    # Rewrite images, scripts, embeds, inputs
    for tag in soup.find_all(["img", "input", "script", "embed", "source"]):
        src = tag.get("src")
        if src:
            res = _resolve_url(src, effective_base)
            if res:
                if tag.name == "embed" and res[0].lower().endswith(".swf"):
                    tag["data-retro-swf"] = res[0]
                tag["src"] = make_asset_url(res[0], asset_ts)

    # Mark Flash <object> tags so bridge.js renders an authentic 2005 Flash Player placeholder
    for obj in soup.find_all("object"):
        swf_url = ""
        data_attr = obj.get("data")
        if data_attr and ".swf" in data_attr.lower():
            res = _resolve_url(data_attr, effective_base)
            if res:
                swf_url = res[0]
        for param in obj.find_all("param"):
            pname = (param.get("name") or "").lower()
            pval = param.get("value") or ""
            if pname in ("movie", "src") and ".swf" in pval.lower():
                res = _resolve_url(pval, effective_base)
                if res:
                    swf_url = res[0]
        if swf_url:
            obj["data-retro-swf"] = swf_url

    # Rewrite <link> stylesheets & favicons
    for link in soup.find_all("link"):
        href = link.get("href")
        if not href:
            continue
        rels = [r.lower() for r in (link.get("rel") or [])] if isinstance(link.get("rel"), list) else [(link.get("rel") or "").lower()]
        res = _resolve_url(href, effective_base)
        if not res:
            continue
        if any(r in ("stylesheet", "icon", "shortcut", "apple-touch-icon") for r in rels) or href.lower().endswith((".css", ".ico")):
            link["href"] = make_asset_url(res[0], asset_ts)
        else:
            link["href"] = make_browse_url(res[0], requested_ts, strict, False, res[1])

    # Rewrite legacy HTML4 background="..." attributes
    for tag in soup.find_all(attrs={"background": True}):
        bg = tag.get("background")
        if bg:
            res = _resolve_url(bg, effective_base)
            if res:
                tag["background"] = make_asset_url(res[0], asset_ts)

    # Rewrite inline style="..."
    for tag in soup.find_all(attrs={"style": True}):
        st = tag.get("style")
        if st and ("url(" in st.lower() or "@import" in st.lower()):
            tag["style"] = rewrite_css(st, effective_base, asset_ts)

    # Rewrite <style> blocks
    for style_tag in soup.find_all("style"):
        if style_tag.string:
            style_tag.string.replace_with(rewrite_css(style_tag.string, effective_base, asset_ts))

    # Neutralize frame-busting in inline <script> blocks
    for sc in soup.find_all("script"):
        if not sc.get("src") and sc.string:
            sc.string.replace_with(neutralize_js(sc.string))

    # Remove any leaked Wayback Machine comments/injections just in case
    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        if "FILE ARCHIVED ON" in str(c) or "WAYBACK TOOLBAR" in str(c):
            c.extract()

    # Inject our invisible browser bridge script + metadata (only on top-level iframe, or minimal on subframe)
    meta_js = (
        f"window.__RETRO_2005__ = {{"
        f"url: {json_escape(page_url)}, "
        f"ts: {json_escape(resolved_ts or requested_ts)}, "
        f"requestedTs: {json_escape(requested_ts)}, "
        f"dateLabel: {json_escape(format_timestamp_human(resolved_ts or requested_ts))}, "
        f"strict: {'true' if strict else 'false'}, "
        f"subframe: {'true' if subframe else 'false'}, "
        f"title: {json_escape(title)}, "
        f"sizeKb: {max(1, len(raw_bytes) // 1024)}"
        f"}};"
    )
    bridge_meta = soup.new_tag("script")
    bridge_meta.string = meta_js
    bridge_script = soup.new_tag("script", src="/static/bridge.js")

    if soup.head:
        soup.head.insert(0, bridge_script)
        soup.head.insert(0, bridge_meta)
    elif soup.html:
        head = soup.new_tag("head")
        head.append(bridge_meta)
        head.append(bridge_script)
        soup.html.insert(0, head)
    else:
        return f"<script>{meta_js}</script><script src=\"/static/bridge.js\"></script>" + str(soup), title, snippet

    return str(soup), title, snippet


def json_escape(val: str) -> str:
    import json
    return json.dumps(val, ensure_ascii=False)


def render_ie6_error_page(
    url: str,
    requested_ts: str,
    reason: str = "NOT_IN_2005",
    post_2005_ts: str = "",
) -> str:
    """Authentic 2005 Internet Explorer 6 'The page cannot be displayed' page."""
    esc_url = html.escape(url)
    host = html.escape(urlparse(url).hostname or url)
    date_label = format_timestamp_human(requested_ts)

    if reason == "NOT_IN_2005":
        headline = "The page cannot be displayed"
        sub = "The page you are looking for is currently unavailable. The Web site might be experiencing technical difficulties, or you may need to adjust your browser settings."
        footer_err = "Cannot find server or DNS Error<br>Internet Explorer"
        time_note = f"<b>2005 Time Machine Note:</b> <code>{esc_url}</code> has no Wayback Machine snapshot from 2005 or earlier."
        if post_2005_ts:
            first_label = format_timestamp_human(post_2005_ts)
            unlock_url = f"/browse?url={quote(url, safe='')}&ts={quote(requested_ts)}&strict=0"
            time_note += (
                f" Its closest archive capture is from <b>{html.escape(first_label)}</b> (after 2005). "
                f"<br><br><a href=\"{unlock_url}\">Disable Strict 2005 Lock for this page &raquo;</a>"
            )
    else:
        headline = "The page cannot be displayed"
        sub = f"Unable to retrieve the archived 2005 snapshot from the Wayback Machine ({html.escape(reason)})."
        footer_err = "Cannot find server or DNS Error<br>Internet Explorer"
        time_note = f"<b>2005 Time Machine Note:</b> Wayback Machine could not serve <code>{esc_url}</code> for {html.escape(date_label)} right now. Try clicking Refresh or choosing another 2005 date."

    google_search_link = f"/google/search?q={quote(host)}&ts={quote(requested_ts)}"
    meta_js = (
        f"window.__RETRO_2005__ = {{"
        f"url: {json_escape(url)}, ts: {json_escape(requested_ts)}, "
        f"requestedTs: {json_escape(requested_ts)}, dateLabel: 'Not archived in 2005', "
        f"strict: true, subframe: false, title: 'Cannot find server', sizeKb: 2}};"
    )

    return f"""<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<html>
<head>
<meta charset="utf-8">
<title>Cannot find server</title>
<script>{meta_js}</script>
<script src="/static/bridge.js"></script>
<style>
  body {{ font-family: Verdana, Arial, sans-serif; font-size: 8pt; color: #000; background: #fff; margin: 24px 30px; }}
  h1 {{ font-family: Verdana, Arial, sans-serif; font-size: 13pt; font-weight: normal; color: #000; margin: 0 0 8px 0; }}
  .icon-cell {{ vertical-align: top; padding-right: 14px; }}
  .ie-i {{ width: 28px; height: 28px; border-radius: 50%; background: #316ac5; color: #fff; font-family: Georgia, serif; font-weight: bold; font-size: 18px; text-align: center; line-height: 28px; border: 1px solid #1a478c; }}
  hr {{ border: 0; border-top: 1px solid #c0c0c0; margin: 14px 0; }}
  ul {{ margin: 8px 0 14px 20px; padding: 0; line-height: 1.65; }}
  a {{ color: #ff0000; }}
  a:visited {{ color: #4e4e4e; }}
  .err-foot {{ font-size: 10pt; font-weight: bold; margin-top: 18px; }}
  .tm-box {{ margin-top: 22px; padding: 10px 12px; background: #ffffe1; border: 1px solid #808080; font-family: Tahoma, Arial, sans-serif; font-size: 11px; max-width: 560px; }}
  .tm-box a {{ color: #0000cc; }}
</style>
</head>
<body>
<table width="540" cellpadding="0" cellspacing="0" border="0">
  <tr>
    <td class="icon-cell"><div class="ie-i">i</div></td>
    <td>
      <h1>{headline}</h1>
      <p>{sub}</p>
      <hr>
      <p>Please try the following:</p>
      <ul>
        <li>Click the <a href="javascript:location.reload()">Refresh</a> button, or try again later.</li>
        <li>If you typed the page address in the Address bar, make sure that it is spelled correctly (<b>{esc_url}</b>).</li>
        <li>Remember: the current system year is <b>2005</b> — websites invented after 2005 do not exist yet!</li>
        <li>Try <a href="{google_search_link}">searching 2005 Google for "{host}"</a> or return to the <a href="/google?ts={quote(requested_ts)}">Google 2005 homepage</a>.</li>
      </ul>
      <div class="err-foot">{footer_err}</div>
      <div class="tm-box">
        {time_note}
      </div>
    </td>
  </tr>
</table>
</body>
</html>"""


def render_wikipedia_2005_fallback(
    title: str,
    rev_timestamp: str,
    body_html: str,
    original_url: str,
    requested_ts: str,
    strict: bool = True,
) -> str:
    """Render an authentic 2005 Wikipedia Monobook page from an exact 2005 revision."""
    soup = BeautifulSoup(body_html, "html.parser")
    # Rewrite internal Wikipedia links to /browse
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("/wiki/"):
            abs_u = "http://en.wikipedia.org" + href
            a["data-retro-url"] = abs_u
            a["href"] = make_browse_url(abs_u, requested_ts, strict)
        elif href.startswith("//"):
            abs_u = "http:" + href
            a["data-retro-url"] = abs_u
            a["href"] = make_browse_url(abs_u, requested_ts, strict)
        elif href.startswith("http://") or href.startswith("https://"):
            abs_u = normalize_2005_url(href)
            a["data-retro-url"] = abs_u
            a["href"] = make_browse_url(abs_u, requested_ts, strict)
    # Remove modern edit section brackets/junk
    for span in soup.find_all("span", class_="mw-editsection"):
        span.decompose()
    # Fix protocol-relative images so they render nicely
    for img in soup.find_all("img", src=True):
        if img["src"].startswith("//"):
            img["src"] = "https:" + img["src"]

    ts_compact = re.sub(r"\D", "", rev_timestamp)[:14] or requested_ts
    date_human = format_timestamp_human(ts_compact)
    esc_title = html.escape(title)
    meta_js = (
        f"window.__RETRO_2005__ = {{"
        f"url: {json_escape(original_url)}, ts: {json_escape(ts_compact)}, "
        f"requestedTs: {json_escape(requested_ts)}, dateLabel: {json_escape(date_human)}, "
        f"strict: {'true' if strict else 'false'}, subframe: false, "
        f"title: {json_escape(title + ' - Wikipedia, the free encyclopedia')}, sizeKb: {max(4, len(body_html)//1024)}}};"
    )

    return f"""<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html>
<head>
<meta charset="utf-8">
<title>{esc_title} - Wikipedia, the free encyclopedia</title>
<script>{meta_js}</script>
<script src="/static/bridge.js"></script>
<style>
  body {{ margin: 0; padding: 0; background: #f9f9f9; font-family: sans-serif; font-size: 13px; color: #000; }}
  #column-one {{ position: fixed; top: 0; left: 0; width: 152px; padding: 8px; font-size: 11px; }}
  .wp-logo {{ text-align: center; padding: 8px 0 12px 0; }}
  .wp-globe {{ width: 88px; height: 88px; margin: 0 auto 4px auto; border-radius: 50%; background: radial-gradient(circle at 35% 35%, #fff, #d8d8d8 65%, #999); border: 1px solid #aaa; line-height: 88px; font-family: Georgia, serif; font-size: 36px; color: #333; }}
  .wp-title {{ font-family: Georgia, serif; font-size: 15px; letter-spacing: 2px; font-variant: small-caps; }}
  .wp-sub {{ font-size: 10px; color: #444; }}
  .portlet {{ background: #fff; border: 1px solid #aaa; margin-bottom: 10px; padding: 6px 8px; }}
  .portlet h5 {{ margin: 0 0 4px 0; font-size: 11px; font-weight: normal; color: #444; border-bottom: 1px solid #ddd; padding-bottom: 2px; }}
  .portlet ul {{ list-style: square; margin: 4px 0 0 14px; padding: 0; line-height: 1.5; }}
  .portlet a {{ color: #002bb8; text-decoration: none; }}
  .portlet a:hover {{ text-decoration: underline; }}
  #content {{ margin: 14px 12px 16px 168px; padding: 14px 18px; background: #fff; border: 1px solid #aaa; line-height: 1.55; }}
  h1.firstHeading {{ font-size: 24px; font-weight: normal; border-bottom: 1px solid #aaa; margin: 0 0 4px 0; padding-bottom: 3px; font-family: sans-serif; }}
  #siteSub {{ font-size: 11px; color: #444; margin-bottom: 12px; }}
  #content a {{ color: #002bb8; text-decoration: none; }}
  #content a:visited {{ color: #5a3696; }}
  #content a:hover {{ text-decoration: underline; }}
  #content h2 {{ font-size: 18px; font-weight: normal; border-bottom: 1px solid #aaa; margin-top: 18px; }}
  #content h3 {{ font-size: 15px; font-weight: bold; margin-top: 14px; }}
  table.infobox, table.wikitable {{ border: 1px solid #aaa; background: #f9f9f9; border-collapse: collapse; font-size: 12px; margin: 6px; }}
  table.infobox {{ float: right; width: 260px; margin-left: 14px; }}
  table.infobox td, table.infobox th, table.wikitable td, table.wikitable th {{ border: 1px solid #ccc; padding: 4px 6px; }}
  .thumb {{ float: right; clear: right; margin: 4px 0 10px 14px; border: 1px solid #ccc; padding: 4px; background: #f9f9f9; font-size: 11px; max-width: 260px; }}
  .thumb img {{ max-width: 100%; height: auto; }}
  #footer {{ margin: 10px 12px 16px 168px; padding: 8px 12px; background: #fff; border-top: 1px solid #fabd23; border-bottom: 1px solid #fabd23; font-size: 11px; color: #333; }}
</style>
</head>
<body>
<div id="column-one">
  <div class="wp-logo">
    <div class="wp-globe">W</div>
    <div class="wp-title">WIKIPEDIA</div>
    <div class="wp-sub">The Free Encyclopedia</div>
  </div>
  <div class="portlet">
    <h5>navigation</h5>
    <ul>
      <li><a href="{make_browse_url('http://en.wikipedia.org/wiki/Main_Page', requested_ts, strict)}">Main Page</a></li>
      <li><a href="{make_browse_url('http://en.wikipedia.org/wiki/Wikipedia:Community_Portal', requested_ts, strict)}">Community portal</a></li>
      <li><a href="{make_browse_url('http://en.wikipedia.org/wiki/Current_events', requested_ts, strict)}">Current events</a></li>
      <li><a href="/google?ts={quote(requested_ts)}">Google 2005</a></li>
    </ul>
  </div>
  <div class="portlet">
    <h5>search (2005)</h5>
    <form action="/google/search" method="get">
      <input type="hidden" name="ts" value="{html.escape(requested_ts)}">
      <input type="text" name="q" value="site:en.wikipedia.org " style="width:124px;font-size:11px;"><br>
      <input type="submit" value="Go" style="margin-top:4px;font-size:11px;">
    </form>
  </div>
</div>
<div id="content">
  <h1 class="firstHeading">{esc_title}</h1>
  <div id="siteSub">From Wikipedia, the free encyclopedia. (Authentic 2005 Revision — {html.escape(date_human)})</div>
  {str(soup)}
</div>
<div id="footer">
  This page was last modified on {html.escape(date_human)} (2005 Wikipedia Monobook Archive). All text is available under the terms of the GNU Free Documentation License.
</div>
</body>
</html>"""
