# Foundation App - Residential Foundations Job Tracker

A simple web app for residential foundation crews to:
- View and download house prints, plot plans, and notes
- Add job notes and takeoffs (footing LF, wall SF, concrete, rebar, etc.)
- Track form panel sets (assign to jobs / mark available)
- Central place for the owner to pull info for invoicing

## Quick Start

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the app:
   ```bash
   python app.py
   ```

3. Open in browser: http://localhost:5000

## Default Logins
- **Admin** (owner): `admin` / `admin123`
- **Footing Foreman**: `footing1` / `footing`
- **Wall Foreman**: `wall1` / `wall`

## Features
- Create jobs (admin)
- Upload/download files per job (prints, plot plans, notes)
- Add text notes + structured takeoffs
- Track form panel inventory and assignments
- Admin invoicing dashboard showing all notes/takeoffs

## Notes
- Files are stored in the `uploads/` folder
- Database is `foundation.db` (SQLite - single file)
- Mobile-friendly (uses Bootstrap)
- Change the secret key in `app.py` before any real use
- For multiple devices on a job site, run on a local network computer or deploy to a simple host

## Customization Ideas
- Add more takeoff fields
- Photo upload for job site pics
- Simple invoice export (CSV)
- Better user management
