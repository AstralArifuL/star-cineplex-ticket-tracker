# Star Cineplex Ticket Tracker

Watches the official Star Cineplex website for **Avengers: Doomsday** every 30 minutes (Asia/Dhaka)
and emails you when tickets go **LIVE**. **Bashundhara City is the primary branch**: it is shown first
and listed first in every email.

**How it avoids false alarms:** a branch is LIVE only if the movie page was found, a *bookable* link
(not sold out / coming soon / disabled) sits next to exactly one branch name **and** a showtime, and that
booking link opens successfully. If the site is down or the layout is unclear, nothing is sent.
**No duplicates:** the database allows one successful alert per movie + branch + email.

Stack: HTML/CSS/JS · Python (FastAPI) · SQLite · SMTP · APScheduler.

## 1. Run on your Windows PC (test first)
1. Install Python 3.12 from python.org (tick **Add Python to PATH**).
2. Open the project folder, then in the address bar type `cmd` and press Enter. Run:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
3. Open `.env` in Notepad and fill in the email + `ADMIN_TOKEN` (see step 2 below).
4. See what the tracker sees on the real site: `python -m tools.inspect_site`
5. Start it: `uvicorn app.main:app --port 8000` → open http://localhost:8000
6. Tests: `pytest`

## 2. Email setup (Gmail example)
Turn on 2-Step Verification, then create an **App Password** (Google Account → Security → App passwords).
Put it in `SMTP_PASSWORD`. Never use your normal password and never commit `.env`.

## 3. Put the code on GitHub
Create an empty repository on github.com, then in the project folder:
```
git init
git add .
git commit -m "Star Cineplex Ticket Tracker"
git branch -M main
git remote add origin https://github.com/YOUR-NAME/star-cineplex-ticket-tracker.git
git push -u origin main
```
`.gitignore` already keeps `.env` and the database out of GitHub.

## 4. Run 24/7 in the cloud
Your PC/phone can be off, but the server must stay awake **and** keep its database file.
- **Render (included `render.yaml`)**: New → Blueprint → pick your GitHub repo. Fill in `SMTP_USER`,
  `SMTP_PASSWORD`, `EMAIL_FROM`. Render generates `ADMIN_TOKEN` (copy it from the Environment tab).
  An always-on paid plan with a disk is used so the server never sleeps and duplicate-protection survives restarts.
  Check Render's current pricing.
- Free tiers usually **sleep** or **wipe the disk** on restart, which can delay checks or cause repeat alerts.
  Fly.io or Railway with a volume also work: use the `Dockerfile`, mount a volume, and set `DB_PATH` to it.
- Always run **one** worker (the Dockerfile already does).

## 5. Use it
Open your site → enter the admin token → add email addresses → **Send test email** → **Check now**.

## Important: the site layout
I could not open starcineplex.com from where this was built, so the parser is generic and **untested against
the live site**. Run `python -m tools.inspect_site` once. If the movie is on the site but branches show
NOT_LISTED, adjust `KNOWN_BRANCHES` (exact names as the site spells them) or `BOOKING_REGEX` in `.env`,
or edit `parse_movie_page` in `app/scraper.py`. Also check the site's terms of use; checks run only every
30 minutes with a polite User-Agent.
