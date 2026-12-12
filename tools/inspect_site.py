"""Run this once to see what the tracker sees on the official site:
    python -m tools.inspect_site
It prints the movie links found and the per-branch result. If every branch says
NOT_LISTED but the site clearly shows the movie, the site's layout needs a small
parser tweak in app/scraper.py (or set KNOWN_BRANCHES / BOOKING_REGEX in .env)."""
from app.config import load_settings
from app.scraper import scan

s = load_settings()
r = scan(s)
print("Movie found on site :", r.movie_found)
print("Movie page          :", r.page_url)
print("Poster              :", r.poster_url)
for b in r.branches:
    print(f"  {'*' if b.is_primary else ' '} {b.name:<22} {b.status:<11} {b.booking_url or ''}  {b.detail}")
