#!/usr/bin/env python3
"""Build the static recreation of fire.tc.faa.gov from Wayback raw captures.

Inputs (Google Drive archive):
  raw_html/            raw HTML pages fetched with Wayback id_ (original bytes)
  _manifests/html_map.tsv       ts <TAB> original_url <TAB> raw_html-relative path
  _manifests/latest_manifest.txt  urlkey original ts mimetype status length

Output:
  <repo>/site/         static site, lowercase paths
                       file links rewritten to FILE_BASE + canonical captured path
"""
import os, re, sys, html, urllib.parse, pathlib, collections
from archive_files import DRIVE, load_inventory

RAW = os.path.join(DRIVE, "raw_html")
MAP = os.path.join(DRIVE, "_manifests", "html_map.tsv")
REPO = pathlib.Path(__file__).resolve().parent.parent
# Windows caps paths at 260 chars unless long paths are enabled system-wide; the deepest
# site/ pages blow past that when the repo sits in a long folder (a git worktree, say),
# so address the output tree through the \\?\ prefix, which lifts the limit.
if os.name == "nt" and not str(REPO).startswith("\\\\?\\"):
    REPO = pathlib.Path("\\\\?\\" + str(REPO))
OUT = REPO / "site"
FILE_BASE = os.environ.get("FILE_BASE", "/files")  # where pdf/ppt/zip/etc. are served
WAYBACK_FALLBACK = "https://web.archive.org/web/2024/"  # for links whose target was never captured locally
SITE_BASE = "https://firesafety.aeroblazelab.com"  # public origin: canonical urls + sitemap
# Hand-kept 301s for addresses Google indexed that no longer resolve to a page:
# (source path, destination path). Appended to the generated _redirects rules.
MANUAL_REDIRECTS = [
    # An early build published the 2004 fuel-session PowerPoint's url as a page; the
    # file was never hosted here, so send it to the session page that lists the paper.
    ("/2004conference/files/fuel/p.panchenko&n.lavro_light_amphibian_aircraft+be-103.ppt.html",
     "/2004conference/html/fuel1.htm"),
    ("/2004conference/files/fuel/p.panchenko&n.lavro_light_amphibian_aircraft+be-103.ppt",
     "/2004conference/html/fuel1.htm"),
    # the percent-encoded spelling the host's own 307 used to send that address to
    ("/2004conference/files/fuel/p.panchenko%26n.lavro_light_amphibian_aircraft%2Bbe-103.ppt.html",
     "/2004conference/html/fuel1.htm"),
    ("/2004conference/files/fuel/p.panchenko%26n.lavro_light_amphibian_aircraft%2Bbe-103.ppt",
     "/2004conference/html/fuel1.htm"),
]
# bodies of the original server's error pages (both were served with a 200)
SOFT404_MARKS = ("Oops, an error has occured", "Error processing SSI file")

HOST_RE = re.compile(r"^https?://(www\.)?fire\.tc\.faa\.gov(:80)?", re.I)

def norm_key(path_query: str) -> str:
    """case-insensitive lookup key for a site-relative url (no leading slash)"""
    return urllib.parse.unquote(path_query).lstrip("/").lower()

def qsafe(query: str) -> str:
    """must mirror the bash capture naming: tr -c 'A-Za-z0-9._=-' '_' | cut -c1-80"""
    return re.sub(r"[^A-Za-z0-9._=-]", "_", query)[:80]

def pretty(site: str) -> str:
    """Public url of a site path. The host (Cloudflare static assets, html_handling
    auto-trailing-slash) serves /dir/index.html at /dir/ and /page.html at /page and
    307-redirects any other spelling, so links, canonicals and the sitemap must all
    use this form, percent-encoded the way Cloudflare canonicalizes it (= , & ...)."""
    if site.endswith("/index.html"):
        site = site[: -len("index.html")]
    elif site.endswith(".html"):
        site = site[: -len(".html")]
    # A capture of an original /x.html page is stored as x.html.html, so its public
    # url would be /x.html; where a page x.html also exists (about.html.html is the
    # 2000 "About Us", about.html the 2024 one) the host 307s /x.html to /x, so that
    # is the url to publish: the newer page supersedes the old one.
    while site.endswith(".html") and site in surviving:
        site = site[: -len(".html")]
    return urllib.parse.quote(site, safe="/")

def canonical_link(site: str) -> str:
    return f'<link rel="canonical" href="{SITE_BASE}{pretty(site)}"/>'

# ---- load html map: original url -> static site path (lowercase) ----
surviving = set()  # site paths that survive the capture-drop phase, filled below
html_lookup = {}   # norm_key -> site path ("/..." lowercase)
raw_to_site = {}   # raw file (drive-relative, / separators) -> (site path, original url)
with open(MAP, encoding="utf-8") as f:
    for line in f:
        parts = line.rstrip("\n").split("\t")
        if len(parts) != 3:
            continue
        ts, orig, rawrel = parts
        rel = HOST_RE.sub("", orig).lstrip("/")
        path, _, query = rel.partition("?")
        if query:
            site = f"{path}__Q_{qsafe(query)}.html"
        elif rel == "" or rel.endswith("/"):
            site = f"{path}index.html"
        elif path.lower().endswith("/index.html") or path.lower() == "index.html":
            site = path  # the directory and its default document are the same page
        else:
            site = f"{path}.html"
        site = "/" + site.lower()
        html_lookup[norm_key(rel)] = site
        raw_to_site[rawrel.replace("\\", "/")] = (site, orig)

# ---- load file inventory: norm path -> path as stored on disk / the file host ----
# (not the Wayback manifest: its spelling of a path can differ in case from the file
# actually archived, and the file host is case-sensitive)
file_lookup = load_inventory(refresh="--reinventory" in sys.argv)

# ---- drop soft-404 and empty captures ----
# Before going offline the original server answered dead dynamic pages and garbage
# urls (strings harvested from scripts) with its error page and a 200 status, so the
# latest capture of ~1,600 urls is that page. It carries no content: drop those pages
# and forget their urls, so links to them degrade to a Wayback lookup (which may still
# find an earlier, real capture) instead of landing on an archived error message.
# The same goes for the SSI include-error variant and for dynamic pages captured
# without their query string, which rendered as an empty document.
STRIP_RE = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>|<[^>]*>", re.S | re.I)

def is_empty_page(text: str) -> bool:
    if re.search(r"<(frameset|frame|iframe|img|meta\s+http-equiv)\b", text, re.I):
        return False  # shells with no text of their own still carry content
    return not re.search(r"\w", STRIP_RE.sub("", text))

raw_text = {}
n_captures = len(raw_to_site)
dropped = collections.Counter()
for rawrel, (site, orig) in list(raw_to_site.items()):
    src = os.path.join(DRIVE, rawrel.replace("/", os.sep))
    try:
        text = open(src, encoding="utf-8", errors="replace").read()
    except OSError:
        del raw_to_site[rawrel]
        dropped["unreadable"] += 1
        continue
    if any(mark in text for mark in SOFT404_MARKS):
        del raw_to_site[rawrel]
        dropped["error page"] += 1
        continue
    if is_empty_page(text):
        del raw_to_site[rawrel]
        dropped["empty"] += 1
        print("  empty capture dropped:", site)
        continue
    raw_text[rawrel] = text
surviving = {site for site, _ in raw_to_site.values()}
for k in [k for k, s in html_lookup.items() if s not in surviving]:
    del html_lookup[k]
print("captures dropped:", n_captures - len(raw_to_site), dict(dropped))

BANNER_CSS = """/* single source of truth for the archive banner, referenced by every page */
#archive-banner {
  background: #ffc107;
  color: #1a1a1a;
  padding: 12px 16px;
  font-size: 15px;
  line-height: 1.6;
  text-align: center;
  font-family: Arial, Helvetica, sans-serif;
  border-bottom: 3px solid #1a1a2e;
}
#archive-banner strong.lead { font-size: 16px; }
#archive-banner a { color: #0b4ea2; font-weight: bold; }

/* first-visit notice modal */
#archive-modal-overlay {
  position: fixed; inset: 0; background: rgba(10,10,30,.65);
  z-index: 99999; display: flex; align-items: center; justify-content: center; padding: 16px;
}
#archive-modal {
  background: #fff; max-width: 560px; border-radius: 8px; padding: 26px 30px;
  font-family: Arial, Helvetica, sans-serif; font-size: 15px; line-height: 1.6; color: #1a1a1a;
  box-shadow: 0 12px 40px rgba(0,0,0,.4); border-top: 6px solid #ffc107;
}
#archive-modal h2 { margin: 0 0 10px; font-size: 21px; }
#archive-modal button {
  margin-top: 16px; padding: 10px 22px; font-size: 15px; font-weight: bold;
  background: #0b4ea2; color: #fff; border: 0; border-radius: 5px; cursor: pointer;
}
#archive-modal button:hover { background: #09407f; }

/* handbook: standout official-source notice + collapsed historical content */
.handbook-official {
  background: #fff3cd; border: 3px solid #e67e22; border-radius: 8px;
  padding: 20px 24px; margin: 16px 0; font-size: 17px; line-height: 1.7;
}
.handbook-official .hb-title { font-size: 20px; color: #b34700; }
.handbook-reveal {
  display: inline-block; margin: 6px 0 18px; padding: 10px 20px; font-size: 15px;
  background: #e9ecef; color: #333; border: 1px solid #adb5bd; border-radius: 5px; cursor: pointer;
}
.handbook-reveal:hover { background: #dde0e3; }
.hb-hidden { display: none !important; }

/* ROSA P (National Transportation Library) now hosts the official report collection */
.rosap-official {
  background: #e8f1fb; border: 3px solid #0b4ea2; border-radius: 8px;
  padding: 16px 22px; margin: 16px 0; font-size: 16px; line-height: 1.7;
}
.rosap-official .ro-title { font-size: 19px; color: #0b4ea2; }
.rosap-link {
  display: inline-block; margin-left: 6px; padding: 0 6px; font-size: 11px; font-weight: bold;
  line-height: 18px; vertical-align: middle; white-space: nowrap; text-decoration: none;
  color: #0b4ea2; background: #e8f1fb; border: 1px solid #0b4ea2; border-radius: 3px;
}
a.rosap-link:hover { background: #0b4ea2; color: #fff; text-decoration: none; }
.rosap-ext {
  display: inline-block; margin-left: 4px; padding: 0 5px; font-size: 11px; line-height: 18px;
  white-space: nowrap; color: #555; background: #f1f1f1; border: 1px solid #ccc; border-radius: 3px;
}
"""

ARCHIVE_JS = r"""// first-visit notice: shown once per browser session
(function () {
  var KEY = "archiveNoticeSeen";
  try { if (sessionStorage.getItem(KEY)) return; } catch (e) {}
  function show() {
    var o = document.createElement("div");
    o.id = "archive-modal-overlay";
    o.innerHTML = '<div id="archive-modal" role="dialog" aria-modal="true" aria-labelledby="am-title">' +
      '<h2 id="am-title">&#9888;&#65039; Unofficial Historical Archive</h2>' +
      '<p>This is a preserved <strong>snapshot of the former FAA Fire Safety website</strong> ' +
      '(fire.tc.faa.gov) as captured through <strong>October&nbsp;2025</strong>, rebuilt from the ' +
      'Internet Archive after the original site went offline.</p>' +
      '<p><strong>Content is historical record only and is no longer being updated.</strong> ' +
      'This archive is not affiliated with or endorsed by the Federal Aviation Administration. ' +
      'For current regulations and guidance, use the FAA’s ' +
      '<a href="https://drs.faa.gov/" target="_blank" rel="noopener">Dynamic Regulatory System (DRS)</a>. ' +
      'Fire Safety Branch <strong>technical reports</strong> are now officially published in the National Transportation Library’s ' +
      '<a href="https://rosap.ntl.bts.gov/cbrowse?parentId=dot:92481" target="_blank" rel="noopener">ROSA P “FAA Fire Safety” collection</a>; ' +
      'legacy reports, meeting presentations and conference material not on ROSA P remain available here.</p>' +
      '<p style="font-size:13.5px;color:#555;">Built and hosted by ' +
      '<a href="https://www.aeroblazelab.com/" target="_blank" rel="noopener">Aeroblaze Laboratory</a> ' +
      'to keep these essential presentations, reports, and test resources accessible to the community ' +
      'while official channels are unavailable. <a href="/about-archive">About this archive &rarr;</a></p>' +
      '<button type="button" id="am-ok">I understand &mdash; view the archive</button></div>';
    document.body.appendChild(o);
    document.getElementById("am-ok").addEventListener("click", function () {
      try { sessionStorage.setItem(KEY, "1"); } catch (e) {}
      o.remove();
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", show);
  else show();
})();

// handbook: collapse historical content behind a reveal button.
// The chapter listing spans several layout containers, so instead of a wrapper
// div we hide every element that FOLLOWS the button (walking sibling chains up
// to <main>/<body>), which works regardless of nesting.
(function () {
  var btn = document.getElementById("handbook-reveal-btn");
  if (!btn) return;
  var stopAt = btn.closest("main") || document.body;
  var hidden = [];
  var node = btn;
  while (node && node !== stopAt) {
    for (var sib = node.nextElementSibling; sib; sib = sib.nextElementSibling) {
      if (sib.tagName === "SCRIPT" || sib.tagName === "FOOTER") continue;
      hidden.push(sib);
      sib.classList.add("hb-hidden");
    }
    node = node.parentElement;
  }
  btn.addEventListener("click", function () {
    hidden.forEach(function (el) { el.classList.remove("hb-hidden"); });
    btn.style.display = "none";
  });
})();
"""

BANNER = """
<div id="archive-banner">
<strong class="lead">&#9888;&#65039; UNOFFICIAL ARCHIVE</strong> &mdash; a <strong>snapshot of the former FAA Fire Safety website</strong> (fire.tc.faa.gov) as of <strong>October 2025</strong>, preserved from the
<a href="https://web.archive.org/web/20241207155156/https://www.fire.tc.faa.gov/">Internet Archive</a>.
<strong>Historical record only; no longer updated. Not affiliated with or endorsed by the FAA.</strong>
&middot; <a href="/about-archive">About this archive</a>
</div>
"""
BANNER_LINK = ('<link href="/archive-assets/banner.css" rel="stylesheet"/>'
               '<link rel="icon" href="/archive-assets/favicon.svg" type="image/svg+xml"/>'
               '<script src="/archive-assets/archive.js" defer></script>')

FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<circle cx="32" cy="32" r="30" fill="#b22222"/>
<path d="M32 12c4 8 12 12 12 22a12 12 0 0 1-24 0c0-6 3-9 6-13 0 4 2 6 4 7-1-5 0-11 2-16z" fill="#ffc107"/>
</svg>
"""

PAGE_404 = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>Not Found : FAA Fire Safety Archive</title>
<link href="/archive-assets/banner.css" rel="stylesheet"/>
<link rel="icon" href="/archive-assets/favicon.svg" type="image/svg+xml"/>
<style>
body { font-family: Arial, Helvetica, sans-serif; margin: 0; color: #1a1a1a; }
.wrap { max-width: 640px; margin: 60px auto; padding: 0 20px; text-align: center; }
h1 { font-size: 26px; }
.actions a, .actions button {
  display: inline-block; margin: 8px; padding: 10px 20px; font-size: 15px;
  background: #0b4ea2; color: #fff; border: 0; border-radius: 5px;
  text-decoration: none; cursor: pointer;
}
.muted { color: #555; font-size: 14px; line-height: 1.6; }
</style>
</head>
<body>
<div id="archive-banner">
<strong class="lead">&#9888;&#65039; UNOFFICIAL ARCHIVE</strong> &mdash; snapshot of the former FAA Fire Safety website (fire.tc.faa.gov) as of October 2025.
</div>
<div class="wrap">
<h1>&#128293; Page not found in this archive</h1>
<p class="muted">This page or file may not have been captured before the original FAA Fire Safety
site went offline, or the address may have changed. Two good options:</p>
<div class="actions">
<a href="/reports/browse">Search the Reports &amp; Presentations Index</a>
<button type="button" id="wb">Look for this page on the Wayback Machine</button>
</div>
<p class="muted"><a href="/">&larr; Back to the archive home page</a> &middot; <a href="/about-archive">About this archive</a></p>
</div>
<script>
document.getElementById("wb").addEventListener("click", function () {
  location.href = "https://web.archive.org/web/2024/https://www.fire.tc.faa.gov" +
    location.pathname + location.search;
});
</script>
</body>
</html>
"""

ROBOTS_TXT = """User-agent: *
Allow: /

Sitemap: https://firesafety.aeroblazelab.com/sitemap.xml
"""

ABOUT_CONTENT = """
<a name="content"></a>
<div class="container-fluid">
<h2>About This Archive</h2>

<p><strong>This is an unofficial, historical archive of the former FAA Fire Safety website</strong>
(<code>fire.tc.faa.gov</code>) &mdash; the online home of the Fire Safety Branch at the FAA William J.
Hughes Technical Center. The original site went offline and was not restored. This archive is a
<strong>snapshot as captured through October 2025</strong>, rebuilt from pages and files preserved by the
<a href="https://web.archive.org/web/20241207155156/https://www.fire.tc.faa.gov/">Internet Archive&rsquo;s Wayback Machine</a>.
It is not affiliated with or endorsed by the Federal Aviation Administration, and its content is
<strong>no longer being updated</strong>.</p>

<h3>Why this exists</h3>
<p>For decades, the Fire Safety site was where the aviation community went for fire test methods, the
<em>Aircraft Materials Fire Test Handbook</em>, working-group meeting presentations, training videos, and
over a thousand technical reports &mdash; material that labs, manufacturers, designated engineering
representatives, and researchers rely on in day-to-day certification work. When the site disappeared,
that access disappeared with it. This archive is a <strong>temporary bridge</strong>: a place to keep those
essential presentations, reports, and files reachable until official channels fully restore them.</p>

<h3>Who built it</h3>
<p>This archive was built and is hosted by
<a href="https://www.aeroblazelab.com/"><strong>Aeroblaze Laboratory</strong></a>, an independent
test laboratory specializing in aerospace materials testing and certification. Aeroblaze depends on
&mdash; and believes in open access to &mdash; this body of public fire-safety research, and maintains
this archive as a service to the community that uses it.</p>

<h3>What&rsquo;s here, and what isn&rsquo;t</h3>
<ul>
<li>All major sections of the original site: working-group pages, ~68 meeting archives, nine
international conference sites (1998&ndash;2022), the Fire Test Handbook, and a searchable
<a href="/reports/browse">Reports &amp; Presentations Index</a> built from the original report database.</li>
<li>Documents are preserved exactly as published, including original FAA authorship and attribution.</li>
<li>Some content was never captured before the site went offline and could not be recovered; links to
missing items fall back to a Wayback Machine lookup. Pages behind the old meeting-registration login
were never publicly archived.</li>
</ul>

<h3>Official sources</h3>
<p>For current regulations and guidance, use the FAA&rsquo;s
<a href="https://drs.faa.gov/">Dynamic Regulatory System (DRS)</a>.</p>
<p>Fire Safety Branch <strong>technical reports</strong> are now officially published in the National Transportation
Library&rsquo;s <a href="https://rosap.ntl.bts.gov/cbrowse?parentId=dot:92481"><strong>ROSA P &ldquo;FAA Fire Safety&rdquo;
collection</strong></a>, which is the authoritative, maintained copy and includes reports issued after this snapshot was
taken. Every report in the <a href="/reports/browse">Reports &amp; Presentations Index</a> that is also on ROSA P carries a
<span class="rosap-link">ROSA&nbsp;P</span> link to its official record, and reports this archive never captured are listed
from ROSA P. The ROSA P collection holds only the DOT/FAA-numbered report series; the legacy reports (FSR, FAA-RD, FAA-NA,
NBSIR and others), the working-group meeting presentations, the conference sites, the Handbook pages and the training
videos are preserved only here.</p>
<p>Works of the U.S. Government are in the public domain (17 U.S.C. &sect; 105).</p>

<h3>Problems or corrections</h3>
<p>Found a broken link, a missing document you can source, or an error? Open an issue on the
<a href="https://github.com/a-feghali/FAA_Fire_Safety">project&rsquo;s GitHub repository</a>.</p>
</div>
"""

LOGO_OLD = '<img src="/Resources/logoFAA.png" alt="FAA Fire Safety" />'
LOGO_NEW = '<span style="display:inline-block;width:36px;height:36px;border-radius:50%;background:#b22222;color:#fff;font-size:20px;text-align:center;line-height:36px;vertical-align:middle;" aria-hidden="true">&#128293;</span>'

# site-wide alert that is stale in an archive (conference has long since happened/moved)
POSTPONED_RE = re.compile(
    r'<div class="page-header text-center alert alert-info">\s*'
    r'<h2><a href="[^"]*">2025 TRIENNIAL CONFERENCE POSTPONED[^<]*</a></h2>\s*</div>', re.S)

# ---- sign-in removal (registration backend no longer exists) ----
# the whole sidebar sign-in block on the meetings pages is dropped outright
SIGNIN_BLOCK_RE = re.compile(
    r'<div class="content-block">\s*<h3>Sign In</h3>.*?20 minute period of inactivity\.\s*</p>\s*</div>', re.S)
# any other stray login forms (account-creation page etc.) get their fields disabled
SIGNIN_SUBS = [
    (re.compile(r'(<input[^>]*\bname="(?:Email|Password)"[^>]*?)\s*/>', re.I),
     r'\1 disabled style="background:#e9e9e9;color:#888;" />'),
    (re.compile(r'(<button type="submit"[^>]*class="btn btn-primary"[^>]*)>(\s*Sign In\s*)</button>', re.I),
     r'\1 disabled style="opacity:.5;cursor:not-allowed;" title="Sign-in disabled in this archive">\2</button>'),
]

# nav item removed: the Conference entry (conference sites remain reachable from Meetings)
CONFERENCE_NAV_RE = re.compile(r'<li>\s*<a href="/2022Conference/conference\.asp">\s*Conference\s*</a>\s*</li>', re.I)

# meetings page: the offcanvas sidebar held only the sign-in block; once that is
# removed, drop the empty sidebar, its Menu toggle, and widen the content column
EMPTY_SIDEBAR_RE = re.compile(r'<div class="col-md-3 sidebar-offcanvas" id="sidebar">\s*</div>', re.S)
MENU_TOGGLE_RE = re.compile(r'<button type="button" class="btn btn-primary btn-xs" data-toggle="offcanvas">.*?Menu</button>', re.S)

HANDBOOK_NOTE = """
<div class="handbook-official">
<strong class="hb-title">&#128214; Looking for the official, current Handbook?</strong><br/>
The authoritative copies of the <em>Aircraft Materials Fire Test Handbook</em> are maintained in the FAA&rsquo;s
<a href="https://drs.faa.gov/browse"><strong>Dynamic Regulatory System (DRS)</strong></a>:
scroll to the bottom of the DRS browse page, then click <strong>&ldquo;Fire Safety&rdquo;</strong> &rarr;
<strong>&ldquo;Aircraft Materials Fire Test Handbook&rdquo;</strong>.<br/>
<span style="color:#8a6d00;">Note: the separate &ldquo;Revision&nbsp;3&rdquo; entry in DRS is <strong>not yet officially
approved for use</strong>.</span><br/>
<span style="color:#555;">The chapters and appendixes below are preserved for historical record only and are no longer updated.</span>
</div>
"""

# home page: point readers at the official report collection, and say what is only here
ROSAP_NOTE = """
<div class="rosap-official">
<strong class="ro-title">&#128218; Looking for official Fire Safety Branch reports?</strong><br/>
The FAA now publishes its Fire Safety technical reports in the National Transportation Library&rsquo;s
<a href="https://rosap.ntl.bts.gov/cbrowse?parentId=dot:92481"><strong>ROSA P &ldquo;FAA Fire Safety&rdquo; collection</strong></a>
&mdash; the authoritative, maintained copy, including reports issued after this snapshot was taken.<br/>
<span style="color:#555;">This archive still holds what ROSA P does not: the legacy report series (FSR, FAA-RD, FAA-NA, NBSIR &hellip;),
the working-group meeting presentations, the conference sites, the Handbook pages and the training videos.
The <a href="/reports/browse">Reports &amp; Presentations Index</a> links each report to its ROSA P record where one exists.</span>
</div>
"""

HANDBOOK_REVEAL_BTN = '<button type="button" id="handbook-reveal-btn" class="handbook-reveal">&#9660; View historical Handbook chapters &amp; appendixes</button>'

# handbook: Chapters 25 and 26 (the two magnesium-alloy test methods) were never listed in
# the chapter table of the FAA's handbook page, only on its Handbook Archives page (and
# Ch. 25 on the pre-2017 handbook.stm). They get rows in the same format as Ch. 24, labeled
# with their Revision 3 counterparts (A6 and B6). Links are original-site paths so the
# rewriter resolves them against the file inventory like every other chapter link.
HANDBOOK_CH25_26_ROWS = """                    <tr>
                        <td>
                            <div class="btn-group">
                                <a href="/pdf/handbook/00-12_ch25-0617.pdf" name="ch25" class="btn btn-default btn-sm">&nbsp;&nbsp;<span class="glyphicon glyphicon-bookmark"></span>&nbsp;&nbsp;Ch. 25&nbsp;&nbsp;|&nbsp;&nbsp;A6</a>
                                <button type="button" class="btn btn-default btn-sm dropdown-toggle" data-toggle="dropdown" aria-haspopup="true" aria-expanded="false">
                                    <span class="caret"></span>
                                    <span class="sr-only">Toggle Dropdown</span>
                                </button>
                                <ul class="dropdown-menu">
                                    <li class="dropdown-header">Archived Versions</li>
                                    <li role="separator" class="divider"></li>
                                    <li><a href="/pdf/handbook/00-12_ch25-0617.pdf">June 2017</a></li>
                                    <li><a href="/pdf/handbook/00-12_ch25-0217.pdf">Feb. 2017</a></li>
                                    <li><a href="/pdf/handbook/00-12_ch25-0715.pdf">July 2015</a></li>
                                    <li><a href="/pdf/handbook/00-12_ch25.pdf">April 2000</a></li>
                                </ul>
                            </div>
                            
                        </td>
                        <td>
                            Oil Burner Flammability Test for Magnesium Alloy Seat Structure<br />
                            Sonic Burner Assembly and Operation:
                            <a href="/Training/SonicBurnerAssemblyandOperation">View Online</a>  |
                            <a href="video/handbook/SonicBurnerAssemblyOperation.zip">Download</a>
                        </td>
                    </tr>
                    <tr>
                        <td>
                            <div class="btn-group">
                                <a href="/pdf/handbook/00-12_ch26-0325.pdf" name="ch26" class="btn btn-default btn-sm">&nbsp;&nbsp;<span class="glyphicon glyphicon-bookmark"></span>&nbsp;&nbsp;Ch. 26&nbsp;&nbsp;|&nbsp;&nbsp;B6</a>
                                <button type="button" class="btn btn-default btn-sm dropdown-toggle" data-toggle="dropdown" aria-haspopup="true" aria-expanded="false">
                                    <span class="caret"></span>
                                    <span class="sr-only">Toggle Dropdown</span>
                                </button>
                                <ul class="dropdown-menu">
                                    <li class="dropdown-header">Archived Versions</li>
                                    <li role="separator" class="divider"></li>
                                    <li><a href="/pdf/handbook/00-12_ch26-0325.pdf">March 2025</a></li>
                                    <li><a href="/pdf/handbook/00-12_ch26-0219.pdf">Feb. 2019</a></li>
                                    <li><a href="/pdf/handbook/00-12_ch26-1018.pdf">Oct. 2018</a></li>
                                </ul>
                            </div>
                            
                        </td>
                        <td>
                            Test Method to Determine the Flammability and Flame Propagation Characteristics
                            of Magnesium Alloy
                        </td>
                    </tr>
"""
HANDBOOK_CH25_26_TOC = """                            <a href="#ch25" class="list-group-item">Ch. 25&nbsp;&nbsp;|&nbsp;&nbsp;A6</a>
                            <a href="#ch26" class="list-group-item">Ch. 26&nbsp;&nbsp;|&nbsp;&nbsp;B6</a>
"""
# Handbook Archives page: the June 2017 Chapter 25 the FAA site never posted
HANDBOOK_ARCHIVES_CH25_0617 = """                <li><a href="/pdf/handbook/00-12_ch25-0617.pdf">June 2017</a></li>
"""

SCRIPT_STRIP = [
    # Google Analytics (gtag) pair
    re.compile(r'<!-- Global site tag \(gtag\.js\).*?</script>\s*<script>.*?gtag\(\'config\'[^<]*</script>', re.S),
    # Akamai boomerang / mPulse blobs
    re.compile(r'<script>\(window\.BOOMR_mq.*?</script>', re.S),
    re.compile(r'<script>!function\(e\)\{var n="https://s\.go-mpulse\.net.*?</script>', re.S),
    re.compile(r'<script>.{0,200}?BOOMR_lstart.*?</script>', re.S),
    re.compile(r'<script[^>]*src="[^"]*go-mpulse[^"]*"[^>]*>\s*</script>', re.S),
]

URL_ATTR = re.compile(r'''(\b(?:href|src|action)\s*=\s*)(['"])(.*?)\2''', re.I | re.S)

stats = collections.Counter()
unresolved = collections.Counter()
written_pages = set()

def rewrite_url(url: str, page_orig: str) -> str:
    # attribute values are HTML text: 'FAAR&amp;DEfforts.ppt' names the file FAAR&DEfforts.ppt
    u = html.unescape(url.strip())
    if not u or u.startswith(("#", "mailto:", "javascript:", "data:")):
        return url
    # absolute external?
    if re.match(r"^(https?:)?//", u, re.I):
        if not HOST_RE.match(u if u.lower().startswith("http") else "https:" + u):
            stats["external"] += 1
            return url
    # resolve against the page's original url, then strip host
    absu = urllib.parse.urljoin(page_orig, u)
    if not HOST_RE.match(absu):
        stats["external"] += 1
        return url
    rel = HOST_RE.sub("", absu).lstrip("/")
    path, _, query = rel.partition("?")
    frag = ""
    if "#" in path:
        path, _, frag = path.partition("#")
    elif "#" in query:
        query, _, frag = query.partition("#")
    frag = ("#" + frag) if frag else ""
    # the site's inline document viewer: /home/Viewer?path=/pdf/... -> link the file directly
    if norm_key(path) == "home/viewer" and query:
        qs = urllib.parse.parse_qs(query)
        target = (qs.get("path") or [""])[0]
        if target:
            tkey = norm_key(target)
            if tkey in file_lookup:
                stats["viewer_file"] += 1
                return FILE_BASE + urllib.parse.quote(file_lookup[tkey]) + frag
        stats["viewer_unresolved"] += 1
        return WAYBACK_FALLBACK + urllib.parse.quote(absu, safe=":/?&=%")
    # html page? (try exact, then with/without trailing slash)
    key = norm_key(path + ("?" + query if query else ""))
    candidates = [key]
    if not query:
        candidates.append(key.rstrip("/") if key.endswith("/") else key + "/")
    for k in candidates:
        if k in html_lookup:
            stats["page"] += 1
            return pretty(html_lookup[k]) + frag
    # page without its query variant captured -> try bare page
    if query:
        for k in (norm_key(path), norm_key(path) + "/"):
            if k in html_lookup:
                stats["page_dropquery"] += 1
                return pretty(html_lookup[k]) + frag
    # downloadable file?
    fkey = norm_key(path)
    if fkey in file_lookup:
        stats["file"] += 1
        return FILE_BASE + urllib.parse.quote(file_lookup[fkey]) + frag
    # spacer gifs: original site had them at many paths; serve the generated stub
    if fkey.endswith("images/pixel.gif"):
        stats["file"] += 1
        return FILE_BASE + "/reports/images/pixel.gif"
    # the old dynamic report search cannot work statically: send it to the browsable index
    if re.search(r"reports/(searchresults|listresults)\.asp$", norm_key(path)):
        stats["search_to_index"] += 1
        return "/reports/browse"
    # not captured: degrade gracefully to a Wayback Machine lookup instead of a local 404
    stats["unresolved"] += 1
    unresolved[rel[:120]] += 1
    return WAYBACK_FALLBACK + urllib.parse.quote(absu, safe=":/?&=%")

def process(rawrel: str):
    site, orig = raw_to_site[rawrel]
    text = raw_text[rawrel]
    if site in written_pages:
        stats["dup_skipped"] += 1  # a directory and its index.html captured separately
        return
    for rx in SCRIPT_STRIP:
        text = rx.sub("", text)
    text = POSTPONED_RE.sub("", text)
    text = CONFERENCE_NAV_RE.sub("", text)
    text = SIGNIN_BLOCK_RE.sub("", text)
    cleaned = EMPTY_SIDEBAR_RE.sub("", text)
    if cleaned != text:
        text = MENU_TOGGLE_RE.sub("", cleaned).replace(
            '<div class="col-md-9">', '<div class="col-md-12">', 1)
    if "<h3>Sign In</h3>" in text:
        for rx, repl in SIGNIN_SUBS:
            text = rx.sub(repl, text)
    if site in ("/handbook/index.html", "/handbook.html"):
        h2 = "<h2>Aircraft Materials Fire Test Handbook</h2>"
        text = text.replace(h2, h2 + HANDBOOK_NOTE, 1)
        # Resources and regulatory links stay visible; everything from the chapter
        # heading onward is hidden by archive.js (a wrapper div cannot be used here:
        # the region crosses layout-container boundaries, so browsers would pop
        # content back out of it)
        chapters = "<h3>Individual Chapters and Appendixes"
        start = text.find(chapters)
        if start >= 0:
            text = text[:start] + HANDBOOK_REVEAL_BTN + text[start:]
        # Chapters 25 and 26 follow the Ch. 24 row in the table and the sidebar
        ch24 = text.find('name="ch24"')
        end = text.find("</tr>\n", ch24) + len("</tr>\n") if ch24 >= 0 else -1
        if end > 0:
            text = text[:end] + HANDBOOK_CH25_26_ROWS + text[end:]
            toc = '<a href="#ch24" class="list-group-item">'
            t = text.find(toc)
            t = text.find("\n", t) + 1 if t >= 0 else -1
            if t > 0:
                text = text[:t] + HANDBOOK_CH25_26_TOC + text[t:]
            else:
                print("WARN handbook: sidebar Ch. 24 entry not found; Ch. 25/26 not in TOC")
        else:
            print("WARN handbook: Ch. 24 row not found; Ch. 25/26 rows not added")
    if site == "/home/handbookarchives.html":
        li = '                <li><a href="/pdf/handbook/00-12_ch25-0217.pdf">Feb. 2017</a></li>\n'
        if li in text:
            text = text.replace(li, HANDBOOK_ARCHIVES_CH25_0617 + li, 1)
        else:
            print("WARN handbook archives: Ch. 25 Feb. 2017 entry not found; June 2017 not added")
    text = text.replace(LOGO_OLD, LOGO_NEW)
    text = text.replace(
        "Federal Aviation Administration\n                            <br />\n                            Fire Safety",
        "FAA Fire Safety Research &ndash; Unofficial Archive")
    text = URL_ATTR.sub(lambda m: m.group(1) + m.group(2) + rewrite_url(m.group(3), orig) + m.group(2), text)
    # --- post-rewrite chrome wiring (our own paths; the rewriter must not touch them) ---
    # home page: official-source notice (links to our own index, so it goes in after the rewrite)
    if site in ("/index.html", "/home.html.html"):
        anchor = '<a name="content"></a>'
        text = text.replace(anchor, anchor + ROSAP_NOTE, 1)
    # header search box: repoint the dead faa.gov search at the local index
    text = re.sub(r'action="https://web\.archive\.org/web/[^"]*faa\.gov/search/?"|action="https?://(?:www\.)?faa\.gov/search/?"',
                  'action="/reports/browse"', text)
    # meetings: DETAILS links whose detail page was never captured would dead-end
    # on a Wayback lookup; the meeting row already shows date/group/location, so
    # drop the useless link instead (captured detail pages keep their links)
    text = re.sub(r'<a href="https://web\.archive\.org/web/2024/[^"]*meeting_details[^"]*"[^>]*>\s*DETAILS\s*</a>',
                  "", text)
    # nav: Reports entry goes straight to the browsable index, labeled to match it
    text = text.replace('<a href="/reports/reports.asp">Reports</a>',
                        '<a href="/reports/browse">Reports &amp; Presentations</a>')
    # head chrome: banner css/js + canonical. Some captures close the head as </HEAD>
    # and frameset shells / fragments have no head at all, so match loosely.
    head_tags = BANNER_LINK + canonical_link(site)
    text, n = re.subn(r"</head>", lambda m: head_tags + "\n" + m.group(0), text, count=1, flags=re.I)
    if not n:
        text, n = re.subn(r"<(?:body|frameset)\b", lambda m: "<head>" + head_tags + "</head>\n" + m.group(0),
                          text, count=1, flags=re.I)
    if not n:
        text = "<head>" + head_tags + "</head>\n" + text
    text = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + BANNER, text, count=1, flags=re.I)
    dest = OUT / site.lstrip("/")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    written_pages.add(site)
    stats["written"] += 1

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    assets = OUT / "archive-assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "banner.css").write_text(BANNER_CSS, encoding="utf-8")
    (assets / "archive.js").write_text(ARCHIVE_JS, encoding="utf-8")
    (assets / "favicon.svg").write_text(FAVICON_SVG, encoding="utf-8")
    (OUT / "404.html").write_text(PAGE_404, encoding="utf-8")
    (OUT / "robots.txt").write_text(ROBOTS_TXT, encoding="utf-8")
    for rawrel in raw_to_site:
        process(rawrel)
    # about page: reuse the site's own shell (header/nav/footer) around our content
    shell = (OUT / "directions.html").read_text(encoding="utf-8")
    m = re.search(r"(<main[^>]*>)(.*)(</main>)", shell, re.S)
    about = shell[:m.end(1)] + ABOUT_CONTENT + shell[m.start(3):]
    about = re.sub(r"<title>[^<]*</title>", "<title>About This Archive : FAA Fire Safety</title>", about, 1)
    about = re.sub(r'<link rel="canonical" href="[^"]*"/>', canonical_link("/about-archive.html"), about, 1)
    (OUT / "about-archive.html").write_text(about, encoding="utf-8")
    # prune pages left by an earlier build that this one did not write (dropped
    # soft-404 captures, renamed outputs); browse.html belongs to build_reports_index.py
    keep = written_pages | {"/about-archive.html", "/404.html", "/reports/browse.html"}
    pruned = 0
    for p in sorted(OUT.rglob("*.html")):
        if "/" + p.relative_to(OUT).as_posix() not in keep:
            p.unlink()
            pruned += 1
    for d in sorted((d for d in OUT.rglob("*") if d.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    print("stale pages pruned:", pruned)
    # _redirects: the host (Workers static assets, html_handling auto-trailing-slash)
    # answers every other spelling of a page's url with a 307: /page.html -> /page,
    # /dir -> /dir/, and the raw form of a flattened query (/x__q_id=1 -> /x__q_id%3D1).
    # Google treats a 307 as temporary and keeps both urls, so Search Console reports
    # them as duplicates. A _redirects file in the assets directory is applied before
    # asset matching, so the same spellings get an explicit 301 here. Limit: 2,000
    # static rules.
    rules = []
    for site in sorted(keep - {"/404.html"}):
        if not (OUT / site.lstrip("/")).is_file():
            continue
        target = pretty(site)
        if site.endswith("/index.html"):
            d = site[: -len("index.html")]
            rules.append((site, target))
            if d != "/":
                rules.append((d.rstrip("/"), target))
        else:
            rules.append((site, target))
            bare = site[: -len(".html")]
            if urllib.parse.quote(bare, safe="/") != bare:
                rules.append((bare, target))
    rules.extend(MANUAL_REDIRECTS)
    rules = [(src, dst) for src, dst in rules if src != dst]
    if len(rules) > 2000:
        print(f"WARN _redirects: {len(rules)} rules exceed the 2,000 static-rule limit")
    (OUT / "_redirects").write_text(
        "# Generated by tools/build_site.py: permanent (301) redirects for every spelling\n"
        "# of a page url that the host would otherwise answer with a temporary 307.\n"
        + "".join(f"{src} {dst} 301\n" for src, dst in rules), encoding="utf-8")
    print("redirect rules:", len(rules))
    # sitemap: every page at its public url (once: a superseded capture shares the
    # url of the page that replaced it, see pretty())
    urls, seen = [], set()
    for site in sorted(keep - {"/404.html"}):
        if not (OUT / site.lstrip("/")).is_file():
            continue
        u = pretty(site)
        if u in seen:
            continue
        seen.add(u)
        urls.append(f"<url><loc>{SITE_BASE}{u}</loc></url>")
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls) + "\n</urlset>\n", encoding="utf-8")
    print("sitemap urls:", len(urls))
    # copy assets referenced from site root (css/js/images) into site tree from Drive files/
    print("pages:", stats["written"], " link rewrites:", dict(stats))
    print("\nTop unresolved link targets:")
    for k, c in unresolved.most_common(15):
        print(f"  {c:5d}  {k}")

if __name__ == "__main__":
    main()
