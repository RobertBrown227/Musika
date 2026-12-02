#!/usr/bin/env python3
"""Fetch a portrait image for every artist in the Musika library.

Reads artist names and track counts from library.db (read-only), asks Deezer
then iTunes for a picture, and stores accepted images in
~/.cache/musika/artists/<slug>.jpg. Matching is deliberately strict: a wrong
face is worse than a letter avatar, so only near-identical names are accepted
and every rejected candidate ends up in the report.

    python3 tools/library/fetch_artist_art.py --dry-run --limit 10
    python3 tools/library/fetch_artist_art.py

Outputs, per run:
    ~/Music-backup/reports/artist-art-<date>.json   full accounting
    ~/Music-backup/reports/artist-art-<date>.html   contact sheet to eyeball

Manual overrides: drop a file at ~/.local/share/musika/artist-art/<slug>.jpg
and it is used as-is; nothing is downloaded for that artist.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import BACKUP_ROOT  # noqa: E402

DB_PATH = Path.home() / ".local" / "share" / "musika" / "library.db"
CACHE_DIR = Path.home() / ".cache" / "musika" / "artists"
OVERRIDE_DIR = Path.home() / ".local" / "share" / "musika" / "artist-art"
REPORT_DIR = BACKUP_ROOT / "reports"
PROVENANCE_PATH = CACHE_DIR / "_provenance.json"

USER_AGENT = "Musika/0.1 (artist art fetcher; +https://github.com/musika)"
TIMEOUT = 10
MIN_BYTES = 8 * 1024

EXCLUDED_NAMES = {
    "unknown artist", "unknown", "various artists", "various",
    "unknown artist;", "various artist",
}

# "Bob Marley & The Wailers" -> "bob marley"; also feat./with/vs. runs.
SUFFIX = re.compile(
    r"\s+(?:and\s+the|and\s+his|and\s+her|and\s+them|feat|featuring|ft|with|vs)\b.*$"
)
BRACKETS = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
NONWORD = re.compile(r"[^a-z0-9]+")

# Bracketed text we may drop from a *query* ("Artful Dodger (The)"), but never
# when it marks a version/edit, where dropping it would invent a different act.
QUALIFIER = re.compile(r"\b(remix|mix|edit|version|live|instrumental|acoustic|demo|"
                       r"bonus|interlude|explicit|clean|deluxe|single|prod|cover|tribute)\b")

# Artists with no photo on Deezer are 302'd to the empty-hash CDN path
# (d41d8cd9... is MD5 of ""). Several different stock images are served there,
# so the redirect target is the only reliable signal.
PLACEHOLDER_URL = "https://cdn-images.dzcdn.net/images/artist//1000x1000-000000-80-0-0.jpg"
PLACEHOLDER_MARKERS = (
    "/artist//",
    "/artist/d41d8cd98f00b204e9800998ecf8427e/",
)

# Known Deezer stock image, by content hash (belt and braces for the URL check).
STOCK_DIGESTS = {
    "bd8dae144dc585a7eb090e2071fe386bbe0df6ebcc47ee0d96d5ec5c23274530",  # light silhouette
}

# A result carrying any of these is a different act, not the artist.
BAD_QUALIFIER = re.compile(r"\b(cover|tribute|karaoke|made famous|in the style of|"
                           r"lullaby|rockabye|8 bit|string quartet|piano tribute|"
                           r"originally performed)\b")

JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


# --------------------------------------------------------------------------
# names
# --------------------------------------------------------------------------

def normalise(name: str) -> str:
    """Casefold, strip diacritics and punctuation, collapse spaces, drop 'the'."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold().replace("&", " and ")
    s = NONWORD.sub(" ", s)
    s = " ".join(s.split())
    if s.startswith("the "):
        s = s[4:]
    return s


def strip_qualifiers(name: str) -> str:
    """Drop '(The)'-style tags, but keep anything that marks a version/edit."""
    if any(QUALIFIER.search(m.group(1).casefold()) for m in BRACKETS.finditer(name)):
        return name
    return " ".join(BRACKETS.sub(" ", name).split())


def trim_suffix(norm: str) -> str:
    return SUFFIX.sub("", norm).strip()


def judge(query_norm: str, candidate_norm: str) -> str | None:
    """Return 'exact', 'fuzzy' or None. Nothing else is ever accepted."""
    if not candidate_norm or not query_norm:
        return None
    if BAD_QUALIFIER.search(candidate_norm):
        return None
    if candidate_norm == query_norm:
        return "exact"
    if trim_suffix(candidate_norm) == query_norm:
        return "fuzzy"
    if trim_suffix(candidate_norm) == trim_suffix(query_norm) != query_norm:
        return "fuzzy"
    if trim_suffix(query_norm) == candidate_norm and trim_suffix(query_norm):
        return "fuzzy"
    return None


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:80].strip("-")
    return s or "artist"


def unique_slugs(names: list[str]) -> dict[str, str]:
    """Slug per artist, disambiguated by name so results stay deterministic."""
    seen: dict[str, int] = {}
    out: dict[str, str] = {}
    for name in names:
        base = slugify(name)
        n = seen.get(base, 0)
        seen[base] = n + 1
        out[name] = base if n == 0 else f"{base}-{n + 1}"
    return out


# --------------------------------------------------------------------------
# library
# --------------------------------------------------------------------------

def read_artists(db_path: Path) -> list[tuple[str, int]]:
    uri = f"file:{db_path}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            """
            SELECT a.name AS name, COUNT(t.id) AS tracks
            FROM artists a
            JOIN tracks t ON t.artist_id = a.id
            GROUP BY a.id
            HAVING tracks > 0
            ORDER BY tracks DESC, a.name COLLATE NOCASE
            """
        ).fetchall()
    finally:
        con.close()
    keep = []
    for row in rows:
        name = (row["name"] or "").strip()
        if not name or name.casefold() in EXCLUDED_NAMES:
            continue
        keep.append((name, int(row["tracks"])))
    return keep


# --------------------------------------------------------------------------
# http
# --------------------------------------------------------------------------

class RateLimiter:
    """At most one request per `interval` seconds, per named source."""

    def __init__(self, interval: float = 1.0):
        self.interval = interval
        self.last: dict[str, float] = {}

    def wait(self, key: str) -> None:
        prev = self.last.get(key)
        if prev is not None:
            delay = self.interval - (time.monotonic() - prev)
            if delay > 0:
                time.sleep(delay)
        self.last[key] = time.monotonic()


LIMITER = RateLimiter(1.0)


def http_get(url: str, source: str) -> tuple[bytes, str, str]:
    """GET with UA, 10s timeout, one retry. Returns (body, content-type, final URL)."""
    last: Exception | None = None
    for attempt in range(2):
        LIMITER.wait(source)
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json,image/*;q=0.9,*/*;q=0.5",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read(), resp.headers.get("Content-Type", ""), resp.geturl()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            if attempt == 0:
                time.sleep(2.0)
    raise last if last else RuntimeError("request failed")


def get_json(url: str, source: str) -> dict | None:
    try:
        body, _, _ = http_get(url, source)
        return json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return None


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------

@dataclass
class Candidate:
    name: str
    image_url: str | None
    source: str

    @property
    def norm(self) -> str:
        return normalise(self.name)


def deezer_candidates(query: str) -> list[Candidate]:
    url = "https://api.deezer.com/search/artist?" + urllib.parse.urlencode(
        {"q": query, "limit": 5}
    )
    data = get_json(url, "deezer")
    if not data or "data" not in data:
        return []
    out = []
    for item in data.get("data") or []:
        name = (item.get("name") or "").strip()
        if not name:
            continue
        out.append(Candidate(name, item.get("picture_xl") or item.get("picture_big"), "deezer"))
    return out


def itunes_candidates(query: str) -> list[Candidate]:
    """musicArtist gives names but no artwork, so borrow art from a song hit."""
    base = "https://itunes.apple.com/search?"
    names = get_json(
        base + urllib.parse.urlencode({"term": query, "entity": "musicArtist", "limit": 5}),
        "itunes",
    )
    accepted: list[Candidate] = []
    for item in (names or {}).get("results") or []:
        name = (item.get("artistName") or "").strip()
        if not name:
            continue
        art = item.get("artworkUrl100")
        if art:
            art = art.replace("100x100bb", "600x600bb")
        accepted.append(Candidate(name, art, "itunes"))
    if any(c.image_url for c in accepted):
        return accepted

    # No artwork on the artist records: look up their releases instead.
    songs = get_json(
        base + urllib.parse.urlencode({"term": query, "entity": "song", "limit": 10}),
        "itunes",
    )
    by_name: dict[str, Candidate] = {}
    for item in (songs or {}).get("results") or []:
        name = (item.get("artistName") or "").strip()
        art = item.get("artworkUrl100")
        if not name or not art or name in by_name:
            continue
        by_name[name] = Candidate(name, art.replace("100x100bb", "600x600bb"), "itunes")
    for cand in accepted:
        hit = by_name.get(cand.name)
        if hit:
            cand.image_url = hit.image_url
    for cand in by_name.values():
        if cand.name not in {c.name for c in accepted}:
            accepted.append(cand)
    return accepted


def pick(candidates: list[Candidate], query: str) -> tuple[str, Candidate] | None:
    """First accepted candidate, preferring exact over fuzzy."""
    q = normalise(query)
    best: tuple[str, Candidate] | None = None
    for cand in candidates:
        verdict = judge(q, cand.norm)
        if verdict == "exact":
            return "exact", cand
        if verdict == "fuzzy" and best is None:
            best = ("fuzzy", cand)
    return best


# --------------------------------------------------------------------------
# images
# --------------------------------------------------------------------------

def sniff(data: bytes) -> str | None:
    if data.startswith(JPEG_MAGIC):
        return "jpeg"
    if data.startswith(PNG_MAGIC):
        return "png"
    return None


def image_problem(data: bytes) -> str | None:
    """Catch stock placeholders and blank frames that pass the magic/size checks.

    Deezer serves a near-white silhouette for artists without a photo and, for
    some, a solid black 1000x1000 frame. Both decode to a couple of colours.
    """
    if hashlib.sha256(data).hexdigest() in STOCK_DIGESTS:
        return "deezer stock placeholder"
    try:
        from PIL import Image
    except ImportError:  # Pillow absent: magic bytes and size are all we have
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            small = im.convert("RGB").resize((32, 32))
            raw = small.tobytes()
    except Exception:
        return "unreadable image data"
    pixels = list(zip(raw[0::3], raw[1::3], raw[2::3]))
    colours = len(set(pixels))
    if colours <= 4:
        return "blank/solid image"
    mean = sum(sum(p) for p in pixels) / (len(pixels) * 3)
    if colours <= 80 and mean > 220:
        return "stock placeholder (near-white)"
    return None


def valid_image(path: Path) -> bool:
    try:
        if path.stat().st_size <= MIN_BYTES:
            return False
        data = path.read_bytes()
    except OSError:
        return False
    return sniff(data[:8]) is not None and image_problem(data) is None


def download_image(url: str, source: str, dest: Path) -> tuple[bool, str, str | None]:
    try:
        body, ctype, final_url = http_get(url, source)
    except Exception as exc:
        return False, f"download failed: {type(exc).__name__}: {exc}", None
    if "html" in ctype.lower():
        return False, "not an image (html response)", None
    if sniff(body[:8]) is None:
        return False, "not a jpeg/png (bad magic bytes)", None
    if len(body) <= MIN_BYTES:
        return False, f"image too small ({len(body)} bytes)", None
    if source == "deezer" and any(m in final_url for m in PLACEHOLDER_MARKERS):
        return False, "deezer stock placeholder (artist has no photo)", None
    problem = image_problem(body)
    if problem:
        return False, problem, None
    digest = hashlib.sha256(body).hexdigest()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(dest)
    return True, "", digest


# --------------------------------------------------------------------------
# main pass
# --------------------------------------------------------------------------

@dataclass
class Result:
    name: str
    slug: str
    tracks: int
    status: str = "failed"
    matched_name: str | None = None
    source: str | None = None
    file: str | None = None
    match_type: str | None = None
    reason: str | None = None
    rejected: list[dict] = field(default_factory=list)
    note: str | None = None
    digest: str | None = None


def query_variants(name: str) -> list[str]:
    """Full name first, then safer variants. Order is the matching priority."""
    base = name.strip().rstrip(";").strip()
    variants = [base]
    stripped = strip_qualifiers(base)
    if stripped and stripped != base:
        variants.append(stripped)
    if "/" in base:
        head = base.split("/")[0].strip()
        if head:
            variants.append(head)
    seen: set[str] = set()
    out = []
    for v in variants:
        key = normalise(v)
        if key and key not in seen:
            seen.add(key)
            out.append(v)
    return out


def is_placeholder(url: str | None) -> bool:
    return not url or "/artist//" in url or url == PLACEHOLDER_URL


def load_provenance() -> dict[str, dict]:
    """Where each cached image came from, so re-runs can still report it."""
    try:
        return json.loads(PROVENANCE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_provenance(entries: dict[str, dict]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    PROVENANCE_PATH.write_text(json.dumps(entries, ensure_ascii=False, indent=0), encoding="utf-8")


def run_one(name: str, tracks: int, slug: str, dry_run: bool,
            prov: dict | None = None, prior: dict | None = None) -> Result:
    res = Result(name=name, slug=slug, tracks=tracks)
    dest = CACHE_DIR / f"{slug}.jpg"

    override = OVERRIDE_DIR / f"{slug}.jpg"
    if override.is_file() and valid_image(override):
        res.status = "manual"
        res.matched_name = name
        res.source = "manual"
        res.file = str(override)
        return res

    if valid_image(dest):
        res.status = "cached"
        known = (prov or {}).get(slug) or {}
        res.matched_name = known.get("matched_name") or name
        res.source = known.get("source") or "cache"
        res.match_type = known.get("match_type")
        res.note = known.get("note")
        res.file = str(dest)
        res.digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        return res

    if prior:
        res.status = "failed"
        res.reason = prior.get("reason")
        res.rejected = prior.get("rejected") or []
        res.note = "reused previous failure (--reuse-failures)"
        return res

    rejected: list[dict] = []
    reasons: list[str] = []
    primary = name.strip().rstrip(";").strip()

    for variant in query_variants(name):
        for source_name, fetcher in (("deezer", deezer_candidates), ("itunes", itunes_candidates)):
            try:
                cands = fetcher(variant)
            except Exception as exc:  # network blew up; try the next source
                reasons.append(f"{source_name}: {type(exc).__name__}")
                continue
            if not cands:
                continue

            picked = pick(cands, variant)
            for cand in cands:
                if picked and cand is picked[1]:
                    continue
                verdict = judge(normalise(variant), cand.norm)
                why = "rejected"
                if verdict:
                    why = "lower_rank"
                elif BAD_QUALIFIER.search(cand.norm):
                    why = "different act (cover/tribute)"
                rejected.append({"name": cand.name, "source": cand.source, "why": why})

            if not picked:
                continue
            kind, cand = picked
            if not cand.image_url or is_placeholder(cand.image_url):
                reasons.append(f"{cand.name}: no photo on {cand.source}")
                continue

            if dry_run:
                res.status = "would-download"
                res.matched_name = cand.name
                res.source = cand.source
                res.match_type = kind
                res.file = str(dest)
                if variant != primary:
                    res.note = f"matched via variant '{variant}'"
                return res

            ok, why, digest = download_image(cand.image_url, cand.source, dest)
            if not ok:
                reasons.append(f"{cand.name} ({cand.source}): {why}")
                continue

            res.status = "downloaded"
            res.matched_name = cand.name
            res.source = cand.source
            res.match_type = kind
            res.file = str(dest)
            res.digest = digest
            if variant != primary:
                res.note = f"matched via variant '{variant}'"
            if kind == "fuzzy":
                res.note = (res.note + "; " if res.note else "") + "fuzzy name match"
            return res

    res.reason = "; ".join(reasons) if reasons else "no exact name match"
    res.rejected = rejected[:3]
    return res


def find_duplicate_images(results: list[Result]) -> dict[str, str]:
    """Same bytes for two artists is a red flag; map digest -> first artist."""
    first: dict[str, str] = {}
    dupes: dict[str, str] = {}
    for res in results:
        if not res.digest:
            continue
        if res.digest in first:
            dupes[res.name] = first[res.digest]
        else:
            first[res.digest] = res.name
    return dupes


def build_report(results: list[Result], args, started: datetime, interrupted: bool) -> dict:
    dupes = find_duplicate_images(results)
    records = []
    for res in results:
        rec = {
            "name": res.name,
            "slug": res.slug,
            "tracks": res.tracks,
            "matched_name": res.matched_name,
            "source": res.source,
            "status": res.status,
            "match_type": res.match_type,
            "file": res.file,
        }
        if res.reason:
            rec["reason"] = res.reason
        if res.rejected:
            rec["rejected"] = res.rejected
        if res.note:
            rec["note"] = res.note
        if res.name in dupes:
            rec["same_image_as"] = dupes[res.name]
        records.append(rec)

    def count(*statuses: str) -> int:
        return sum(1 for r in results if r.status in statuses)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "started_at": started.isoformat(timespec="seconds"),
        "dry_run": args.dry_run,
        "interrupted": interrupted,
        "database": str(args.db),
        "cache_dir": str(CACHE_DIR),
        "totals": {
            "artists": len(results),
            "downloaded": count("downloaded", "cached"),
            "manual": count("manual"),
            "failed": count("failed"),
            "would_download": count("would-download"),
            "cached": count("cached"),
        },
        "artists": records,
    }


def render_html(report: dict) -> str:
    t = report["totals"]
    rows = []
    for rec in report["artists"]:
        status = rec["status"]
        img = ""
        if rec.get("file"):
            p = Path(rec["file"])
            if p.is_file():
                img = f'<img src="{html.escape(p.resolve().as_uri())}" alt="" loading="lazy">'
        reason = rec.get("reason") or ""
        dupe = f'<div class="warn">same image as {html.escape(rec["same_image_as"])}</div>' if rec.get("same_image_as") else ""
        note = f'<div class="note">{html.escape(rec["note"])}</div>' if rec.get("note") else ""
        rej = ""
        if rec.get("rejected"):
            items = ", ".join(
                f'{html.escape(r["name"])} <span class="src">{html.escape(r["source"])}</span>'
                for r in rec["rejected"]
            )
            rej = f'<div class="rej">rejected: {items}</div>'
        rows.append(
            f'<tr class="s-{html.escape(status)}">'
            f'<td class="thumb">{img or "<span class=noimg>none</span>"}</td>'
            f'<td><strong>{html.escape(rec["name"])}</strong>'
            f'<div class="tracks">{rec["tracks"]} tracks</div>{note}</td>'
            f'<td>{html.escape(rec.get("matched_name") or "-")}</td>'
            f'<td>{html.escape(rec.get("source") or "-")}</td>'
            f'<td class="st">{html.escape(status)}'
            f'{(f"<div class=reason>{html.escape(reason)}</div>") if reason else ""}'
            f'{dupe}{rej}</td>'
            f'</tr>'
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Musika artist art review - {html.escape(report["generated_at"][:10])}</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font: 14px/1.4 system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
         margin: 0; padding: 24px; background: #faf9f7; color: #1c1a17; }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }}
  .summary {{ color: #5c564d; margin-bottom: 20px; }}
  .summary b {{ color: #1c1a17; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #e3ded5; vertical-align: top; }}
  th {{ font-size: 12px; text-transform: uppercase; letter-spacing: .04em;
        color: #6b6459; position: sticky; top: 0; background: #faf9f7; }}
  td.thumb {{ width: 96px; }}
  td.thumb img {{ width: 88px; height: 88px; object-fit: cover; border-radius: 6px; display: block;
                  background: #ece7de; }}
  .noimg {{ display: grid; place-items: center; width: 88px; height: 88px; border-radius: 6px;
            background: #ece7de; color: #9a9285; font-size: 11px; }}
  .tracks {{ color: #8a8275; font-size: 12px; }}
  .st {{ width: 26ch; font-size: 12px; }}
  .reason {{ color: #9c3b2e; margin-top: 4px; }}
  .warn {{ color: #8a5b00; margin-top: 4px; }}
  .rej, .note {{ color: #7a7367; font-size: 12px; margin-top: 4px; }}
  .src {{ opacity: .6; }}
  tr.s-failed td {{ background: #fdf6f4; }}
  tr.s-manual td {{ background: #f4f8f2; }}
  tr.s-would-download td {{ background: #f7f7fb; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #17161a; color: #ece9e4; }}
    .summary, .tracks, .rej, .note {{ color: #a9a29a; }}
    th {{ background: #17161a; color: #a9a29a; }}
    th, td {{ border-color: #2e2c33; }}
    tr.s-failed td {{ background: #221a18; }}
    tr.s-manual td {{ background: #1a211a; }}
    tr.s-would-download td {{ background: #1b1b22; }}
  }}
</style>
</head>
<body>
<h1>Artist art review</h1>
<p class="summary">
  {html.escape(report["generated_at"].replace("T", " "))} &middot;
  {t["artists"]} artists &middot;
  <b>{t["downloaded"]}</b> downloaded &middot;
  <b>{t["manual"]}</b> manual &middot;
  <b>{t["failed"]}</b> failed
  {f'&middot; <b>{t["would_download"]}</b> would download' if report["dry_run"] else ""}
  {f'&middot; interrupted' if report["interrupted"] else ""}
</p>
<table>
<thead><tr><th>Image</th><th>Artist</th><th>Matched</th><th>Source</th><th>Status</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
</body>
</html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true", help="match only, download nothing")
    ap.add_argument("--limit", type=int, default=0, help="process at most N artists")
    ap.add_argument("--only", action="append", default=[], metavar="NAME",
                    help="only process these artist names (repeatable)")
    ap.add_argument("--reuse-failures", action="store_true",
                    help="do not re-query artists the previous report marked failed")
    ap.add_argument("--out", type=Path, default=None, help="report path (.json)")
    args = ap.parse_args()

    today = date.today().isoformat()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = args.out or REPORT_DIR / f"artist-art-{today}.json"
    html_path = json_path.with_suffix(".html")

    artists = read_artists(args.db)
    if args.only:
        wanted = {n.casefold() for n in args.only}
        artists = [a for a in artists if a[0].casefold() in wanted]
    if args.limit:
        artists = artists[: args.limit]
    slugs = unique_slugs([n for n, _ in artists])

    started = datetime.now()
    results: list[Result] = []
    provenance = load_provenance()
    prior_failures: dict[str, dict] = {}
    if args.reuse_failures and json_path.exists():
        try:
            previous = json.loads(json_path.read_text(encoding="utf-8"))
            prior_failures = {
                r["name"]: r for r in previous.get("artists", []) if r.get("status") == "failed"
            }
        except (OSError, ValueError, KeyError):
            prior_failures = {}
    print(f"{len(artists)} artists, dry_run={args.dry_run}", file=sys.stderr)

    interrupted = False
    try:
        for i, (name, tracks) in enumerate(artists, 1):
            res = run_one(name, tracks, slugs[name], dry_run=args.dry_run,
                          prov=provenance, prior=prior_failures.get(name))
            results.append(res)
            print(
                f"[{i}/{len(artists)}] {res.status:14} {name}"
                + (f" -> {res.matched_name} ({res.source})" if res.matched_name else "")
                + (f"  [{res.reason}]" if res.reason else ""),
                file=sys.stderr,
            )
    except KeyboardInterrupt:
        interrupted = True
        print("\ninterrupted, writing partial report", file=sys.stderr)

    report = build_report(results, args, started, interrupted)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path.write_text(render_html(report), encoding="utf-8")

    if not args.dry_run:
        for res in results:
            if res.status in {"downloaded", "cached", "manual"} and res.matched_name:
                provenance[res.slug] = {
                    "artist": res.name,
                    "matched_name": res.matched_name,
                    "source": res.source,
                    "match_type": res.match_type,
                    "note": res.note,
                }
            elif res.status == "failed" and res.slug in provenance:
                del provenance[res.slug]
        save_provenance(provenance)

    totals = report["totals"]
    print(json.dumps({
        "ok": True,
        "artists": totals["artists"],
        "downloaded": totals["downloaded"],
        "manual": totals["manual"],
        "failed": totals["failed"],
        "report": str(json_path),
        "contact_sheet": str(html_path),
        "interrupted": interrupted,
    }, indent=2))
    return 130 if interrupted else 0


if __name__ == "__main__":
    sys.exit(main())
