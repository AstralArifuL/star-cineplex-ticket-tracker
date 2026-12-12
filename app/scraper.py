
"""Reads the OFFICIAL Star Cineplex website and decides, per branch, if tickets are LIVE.

Safety rule: a branch is LIVE only when ALL of these are true:
  1. a page that clearly mentions the movie title was found,
  2. a bookable link (not sold-out / coming-soon / disabled) sits in a block that
     names exactly ONE known branch AND contains a showtime like "07:30 PM",
  3. that booking link itself opens successfully (HTTP < 400).
Anything unclear is reported as NOT_LIVE / NOT_LISTED, never as LIVE.
"""
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from .config import Settings

TIME_RE = re.compile(r"\b\d{1,2}[:.]\d{2}\s?(?:AM|PM)\b", re.I)


@dataclass
class BranchResult:
    name: str
    status: str
    is_primary: bool = False
    booking_url: str | None = None
    detail: str = ""


@dataclass
class ScanResult:
    movie_found: bool = False
    poster_url: str | None = None
    page_url: str | None = None
    branches: list[BranchResult] = field(default_factory=list)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower())


def title_matches(text: str, tokens: list[str]) -> bool:
    n = _norm(text)
    return all(t in n.split() or t in n for t in tokens)


def find_movie_links(html: str, base_url: str, tokens: list[str]) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []

    for a in soup.find_all("a", href=True):
        blob = " ".join([
            a.get_text(" ", strip=True),
            a.get("title", ""),
            a["href"].replace("-", " ").replace("_", " ").replace("/", " "),
        ] + [img.get("alt", "") for img in a.find_all("img")])

        if title_matches(blob, tokens):
            url = urljoin(base_url, a["href"])
            if url.startswith("http") and url not in found:
                found.append(url)

    return found[:6]


def _is_disabled(a, blocked: re.Pattern) -> bool:
    classes = " ".join(a.get("class", [])).lower()

    if "disabled" in classes or a.get("aria-disabled", "").lower() == "true":
        return True

    return bool(blocked.search(a.get_text(" ", strip=True)))


def _branch_context(a, names: list[str]):
    """Find the smallest block naming exactly one branch and containing a showtime."""
    node = a

    for _ in range(7):
        node = node.parent

        if node is None:
            break

        text = node.get_text(" ", strip=True)

        if len(text) > 2000:
            break

        hits = [n for n in names if n.lower() in text.lower()]

        if len(hits) > 1:
            break

        if len(hits) == 1 and TIME_RE.search(text):
            return hits[0], text

    return None, ""


def parse_movie_page(html: str, page_url: str, s: Settings):
    """Returns (movie_found, poster_url, {branch_name: BranchResult})."""
    soup = BeautifulSoup(html, "html.parser")
    page_text = soup.get_text(" ", strip=True)

    if not title_matches(page_text, s.movie_tokens):
        return False, None, {}

    poster = None
    og = soup.find("meta", property="og:image")

    if og and og.get("content"):
        poster = urljoin(page_url, og["content"])
    else:
        for img in soup.find_all("img"):
            if title_matches(img.get("alt", ""), s.movie_tokens) and img.get("src"):
                poster = urljoin(page_url, img["src"])
                break

    blocked = re.compile(s.blocked_regex, re.I)
    booking = re.compile(s.booking_regex, re.I)
    results: dict[str, BranchResult] = {}

    for name in s.known_branches:
        if name.lower() in page_text.lower():
            results[name] = BranchResult(
                name,
                "NOT_LIVE",
                detail="Listed, no bookable show yet",
            )

    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)

        if not (
            booking.search(a["href"])
            or booking.search(label)
            or TIME_RE.search(label)
        ):
            continue

        if _is_disabled(a, blocked):
            continue

        branch, ctx = _branch_context(a, s.known_branches)

        if not branch:
            continue

        url = urljoin(page_url, a["href"])

        if not url.startswith("http"):
            continue

        cur = results.get(branch)

        if cur is None or cur.status != "LIVE":
            results[branch] = BranchResult(
                branch,
                "LIVE",
                booking_url=url,
                detail=TIME_RE.search(ctx).group(0) + " show found",
            )

    return True, poster, results


def scan(s: Settings, client: httpx.Client | None = None) -> ScanResult:
    own = client is None

    client = client or httpx.Client(
        headers={"User-Agent": s.user_agent},
        timeout=20,
        follow_redirects=True,
    )

    out = ScanResult()
    merged: dict[str, BranchResult] = {}

    try:
        candidates: list[str] = []

        # Check the direct movie URL first.
        if s.movie_url:
            candidates.append(s.movie_url)

        # Homepage/listing failure must not stop the direct movie check.
        for u in s.start_urls:
            try:
                r = client.get(u)
                r.raise_for_status()

                candidates.append(str(r.url))
                candidates.extend(
                    find_movie_links(r.text, str(r.url), s.movie_tokens)
                )

            except httpx.HTTPError as e:
                print(f"Listing page skipped: {u} ({e})")
                continue

        seen = set()
        unique_candidates = [
            c for c in candidates
            if not (c in seen or seen.add(c))
        ][:8]

        for url in unique_candidates:
            try:
                r = client.get(url)
                r.raise_for_status()

            except httpx.HTTPError as e:
                print(f"Movie candidate skipped: {url} ({e})")
                continue

            found, poster, branches = parse_movie_page(
                r.text, str(r.url), s
            )

            if not found:
                continue

            out.movie_found = True
            out.page_url = out.page_url or str(r.url)
            out.poster_url = out.poster_url or poster

            for name, b in branches.items():
                if (
                    name not in merged
                    or (
                        b.status == "LIVE"
                        and merged[name].status != "LIVE"
                    )
                ):
                    merged[name] = b

        # Independently verify each booking link.
        for b in merged.values():
            if b.status == "LIVE" and b.booking_url:
                try:
                    chk = client.get(b.booking_url)

                    if chk.status_code >= 400:
                        raise ValueError(f"HTTP {chk.status_code}")

                except Exception as e:
                    b.status = "NOT_LIVE"
                    b.detail = f"Link failed verification ({e})"
                    b.booking_url = None

    finally:
        if own:
            client.close()

    for name in s.known_branches:
        b = merged.get(name) or BranchResult(
            name,
            "NOT_LISTED",
            detail=(
                "Movie page not found"
                if not out.movie_found
                else "Branch not listed"
            ),
        )

        b.is_primary = s.primary_keyword in name.lower()
        out.branches.append(b)

    out.branches.sort(key=lambda b: (not b.is_primary, b.name))

    return out
