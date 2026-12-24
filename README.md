# FAA Fire Safety — Unofficial Archive

A static recreation of the former **FAA Fire Safety website** (`fire.tc.faa.gov`), rebuilt from
captures preserved by the [Internet Archive's Wayback Machine](https://web.archive.org/web/20241207155156/https://www.fire.tc.faa.gov/).
The original site — home of the FAA William J. Hughes Technical Center's Fire Safety Branch —
went offline and was not restored; this project preserves its content for the aviation
fire-safety community.

> **⚠️ Unofficial archive.** This project is **not affiliated with or endorsed by the Federal
> Aviation Administration**. Content is preserved for historical record. Works of the U.S.
> Government are in the public domain (17 U.S.C. § 105). FAA logos and seals have been removed
> to avoid any implication of official status. For current official guidance, see the FAA's
> [Dynamic Regulatory System](https://drs.faa.gov/).

## What's here

- `site/` — the deployable static site (~1,050 pages): all section pages, 68+ working-group
  meeting pages, nine conference sites (1998–2022), the Aircraft Materials Fire Test Handbook
  section, and a searchable [Reports & Presentations Index](site/reports/browse.html) covering
  877 technical reports and 1,281 meeting presentations with automatic topic categorization.
- `tools/` — the pipeline that builds it:
  - `build_site.py` — transforms raw Wayback captures into the static site (link rewriting,
    dynamic-URL flattening, tracking-script removal, branding/disclaimer injection).
    `FILE_BASE` env var sets where downloadable files are served from.
    It also writes `site/_redirects`: the host serves `/page.html` at `/page` and answers every
    other spelling with a temporary 307, which Google treats as a duplicate, so the build emits
    an explicit 301 for each such spelling (`/page.html`, `/dir`, and the raw form of a flattened
    query such as `/x__q_id=1`), and lists a superseded capture (`about.html.html`, the 2000
    "About Us") under the url of the page that replaced it rather than as a page of its own.
  - `archive_files.py` — inventory of the file archive (`files/` on the shared drive, mirrored
    to R2). The file host is case-sensitive and the original site's links often differ in case
    from the archived file names, so every file link is resolved against this inventory and
    emitted with the on-disk spelling; a file the archive never got links to Wayback instead
    of 404ing. The walk is cached in `_manifests/files_inventory.txt`; pass `--reinventory`
    to `build_site.py` (or delete the cache) after adding files to the archive.
  - `extract_reports.py` / `extract_presentations.py` — mine report and presentation metadata
    from captured database pages (three markup generations, 2004–2025).
  - `build_reports_index.py` — generates the searchable index page. It also reads
    `site/data/rosap.json`, a crosswalk to the National Transportation Library's
    [ROSA P "FAA Fire Safety" collection](https://rosap.ntl.bts.gov/cbrowse?parentId=dot:92481),
    where the FAA now publishes Fire Safety Branch reports: each archived report that is also
    on ROSA P gets a link to its official record, and reports the archive never captured are
    listed from ROSA P. The crosswalk was built by matching every ROSA P record (237 as of
    November 2026) to the index by report number, then by title; ROSA P refuses non-browser
    clients, so it was harvested from a browser session rather than scripted.
  - `serve.py` — local preview server (serves `site/` plus the file archive).

## Official source

The FAA's Fire Safety Branch reports are now officially published in the National Transportation
Library's [ROSA P "FAA Fire Safety" collection](https://rosap.ntl.bts.gov/cbrowse?parentId=dot:92481).
That collection is the authoritative, maintained copy and includes reports issued after this
snapshot was taken, but it holds only the DOT/FAA-numbered report series (237 records, 1953–2026).
The legacy report series (FSR, FAA-RD, FAA-NA, NBSIR …, about 650 PDFs), the working-group meeting
presentations, the conference sites, the Handbook pages and the training videos exist only in this
archive, which is why it stays up and points to ROSA P rather than replacing itself with a redirect.

## What's not here

The downloadable file archive (~60 GB: 6,700+ PDFs, 1,000+ presentations, training videos) is
too large for git. It lives in object storage (Cloudflare R2) and the site links to it via
`FILE_BASE`. Raw Wayback captures and download manifests are kept offline for reproducibility.

## Build

```bash
python tools/build_site.py          # raw captures -> site/  (--reinventory after adding archive files)
python tools/extract_reports.py    # mine report metadata
python tools/extract_presentations.py
python tools/build_reports_index.py  # generate the index page
python tools/serve.py              # preview at http://localhost:8787
```

## Hosting

Live at **[firesafety.aeroblazelab.com](https://firesafety.aeroblazelab.com)**.

- **Site** — served as static assets by a [Cloudflare Worker](https://developers.cloudflare.com/workers/static-assets/)
  (`wrangler.jsonc` points it at `site/`). Cloudflare watches this GitHub repo and redeploys
  automatically on every push to `main`; pull requests get preview URLs.
- **File archive** — the ~60 GB of PDFs, presentations, and videos live in
  [Cloudflare R2](https://developers.cloudflare.com/r2/) object storage (S3-compatible, zero
  egress fees), served at `files.firesafety.aeroblazelab.com`. The build script's `FILE_BASE`
  environment variable controls where document links point.

## Contributing

Issues and pull requests are welcome — especially reports of broken links, missing documents
you can source elsewhere, or corrections to the automatic topic categorization. All changes to
`main` require review (see `.github/CODEOWNERS`). Please don't commit large binary files;
the file archive lives in object storage, not git.

## License & provenance

- **Archived content** (reports, presentations, page text, images, videos): works of the U.S.
  Government, public domain under 17 U.S.C. § 105. Original authorship and FAA attribution are
  preserved within the documents themselves.
- **Build pipeline** (`tools/`): see `LICENSE`.
- Every page was sourced from the Wayback Machine (latest capture per URL); download manifests
  recording the exact capture timestamps are retained for reproducibility.

## Status

- [x] Full Wayback enumeration (194k captures, 69k unique URLs)
- [x] Site rebuild (1,046 pages after excluding ~1,650 captures of the original server's error pages and empty dynamic pages; ~38k internal links rewritten)
- [x] Reports & Presentations index with topic filters
- [x] PDFs downloaded (6,700+ files, 18 GB)
- [ ] PowerPoint archive download (31 GB, in progress)
- [ ] Videos + 2004 conference files (6 GB, in progress)
- [ ] CSRTG Aircraft Accident Database rebuild (~14,600 captured views)
- [ ] Production hosting (Cloudflare Pages + R2)
