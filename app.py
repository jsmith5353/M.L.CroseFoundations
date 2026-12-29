from flask import Flask, render_template, request, redirect, url_for, session, send_from_directory, flash
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
from datetime import datetime
import json

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'foundation-app-secret-key-change-me')
# Use persistent disk on Render, local folder otherwise
DATA_DIR = os.environ.get('DATA_DIR', '/var/data')
if not os.path.exists(DATA_DIR):
    DATA_DIR = '.'
app.config['UPLOAD_FOLDER'] = os.path.join(DATA_DIR, 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'heic', 'dwg', 'dxf', 'txt', 'doc', 'docx'}

# Custom Jinja filter for JSON
@app.template_filter('fromjson')
def fromjson_filter(s):
    try:
        return json.loads(s or '{}')
    except:
        return {}

# Ensure upload folder exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

def get_db():
    db_path = os.path.join(DATA_DIR, 'foundation.db')
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except:
        pass
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    # Users
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL,
        permissions TEXT DEFAULT '{}'
    )''')
    # Jobs
    c.execute('''CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        address TEXT NOT NULL,
        customer TEXT,
        created_date TEXT,
        status TEXT DEFAULT 'active'
    )''')
    # Files
    c.execute('''CREATE TABLE IF NOT EXISTS files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER,
        filename TEXT,
        stored_name TEXT,
        category TEXT,  -- prints, plot_plan, notes, other, photos
        uploaded_by TEXT,
        upload_date TEXT,
        caption TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    # Notes / Takeoffs
    c.execute('''CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER,
        user_id INTEGER,
        username TEXT,
        role TEXT,
        note_text TEXT,
        takeoff_json TEXT,  -- JSON with structured takeoff
        created_date TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    # Form Panels
    c.execute('''CREATE TABLE IF NOT EXISTS panels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        set_name TEXT NOT NULL,
        panel_type TEXT,
        status TEXT DEFAULT 'available',  -- available, in_use
        job_id INTEGER,
        notes TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    # Excavation data
    c.execute('''CREATE TABLE IF NOT EXISTS excavation (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER UNIQUE,
        elevations TEXT,
        dig_time TEXT,
        equipment TEXT,
        dig_type TEXT,
        garage_jump TEXT,
        hauling_contractor TEXT,
        hauling_hours TEXT,
        hauling_truck TEXT,
        hauling_notes TEXT,
        soil_type TEXT,
        subsurface TEXT,
        notes TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    # Settings for dropdowns
    c.execute('''CREATE TABLE IF NOT EXISTS settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        value TEXT NOT NULL
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS job_assignments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER,
        user_id INTEGER,
        FOREIGN KEY (job_id) REFERENCES jobs(id),
        FOREIGN KEY (user_id) REFERENCES users(id),
        UNIQUE(job_id, user_id)
    )''')
    
    # Default users if none exist
    c.execute("SELECT COUNT(*) FROM users")
    if c.fetchone()[0] == 0:
        users = [
            ('admin', generate_password_hash('admin123'), 'admin'),
            ('footing1', generate_password_hash('footing'), 'footing'),
            ('wall1', generate_password_hash('wall'), 'wall'),
        ]
        c.executemany("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", users)
        # Sample panels
        panels = [
            ('Set A - Footing', 'footing', 'available', None, ''),
            ('Set B - Wall 8ft', 'wall', 'available', None, ''),
            ('Set C - Wall 4ft', 'wall', 'available', None, ''),
        ]
        c.executemany("INSERT INTO panels (set_name, panel_type, status, job_id, notes) VALUES (?, ?, ?, ?, ?)", panels)
    
    # Default dropdown options if none exist
    c.execute("SELECT COUNT(*) FROM settings")
    if c.fetchone()[0] == 0:
        defaults = [
            ('dig_type', 'Full'),
            ('dig_type', 'Daylight'),
            ('dig_type', 'Walk-out w/ slab on grade'),
            ('dig_type', 'Walk-out w/ buried wall'),
            ('truck_type', 'Tri-axle'),
            ('truck_type', 'Tandem'),
            ('contractor', 'Contractor A'),
            ('contractor', 'Contractor B'),
            ('soil_type', 'Clay'),
            ('soil_type', 'Sand'),
            ('soil_type', 'Rock'),
            ('soil_type', 'Mixed'),
        ]
        c.executemany("INSERT INTO settings (category, value) VALUES (?, ?)", defaults)
    
    # Ensure job_schedule table exists (for multi-day)
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS job_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER,
            schedule_date TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (job_id) REFERENCES jobs(id)
        )''')
    except:
        pass
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN scheduled_date TEXT")
    except:
        pass
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN projected_start TEXT")
    except:
        pass
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN status_history TEXT DEFAULT '{}'")
    except:
        pass
    
    conn.commit()
    conn.close()

    # Ensure caption column exists (for existing databases)
    try:
        conn = get_db()
        conn.execute("ALTER TABLE files ADD COLUMN caption TEXT")
        conn.commit()
        conn.close()
    except:
        pass

init_db()

# One-time: move existing active jobs into upcoming
try:
    _c = get_db()
    _c.execute("UPDATE jobs SET status = 'upcoming' WHERE status = 'active'")
    _c.commit()
    _c.close()
except Exception:
    pass

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def has_permission(perm):
    if session.get('role') == 'admin':
        return True
    perms = session.get('permissions', {})
    return perms.get(perm, False)

@app.context_processor
def inject_permissions():
    return dict(has_permission=has_permission)

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            try:
                session['permissions'] = json.loads(user['permissions'] or '{}')
            except:
                session['permissions'] = {}
            flash('Logged in successfully!', 'success')
            return redirect(url_for('calendar'))
        else:
            flash('Invalid username or password', 'danger')
    return render_template('login.html')

@app.route('/change-password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        current = request.form.get('current_password')
        new_pass = request.form.get('new_password')
        confirm = request.form.get('confirm_password')
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (session['user_id'],)).fetchone()
        if not check_password_hash(user['password_hash'], current):
            flash('Current password is wrong', 'danger')
        elif new_pass != confirm:
            flash('New passwords do not match', 'warning')
        elif len(new_pass) < 4:
            flash('Password too short', 'warning')
        else:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                         (generate_password_hash(new_pass), session['user_id']))
            conn.commit()
            flash('Password changed', 'success')
            conn.close()
            return redirect(url_for('jobs'))
        conn.close()
    return render_template('change_password.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/jobs')
@login_required
def jobs():
    search = request.args.get('search', '').strip()
    conn = get_db()
    if session.get('role') == 'admin':
        if search:
            jobs_list = conn.execute(
                "SELECT * FROM jobs WHERE status NOT IN ('complete', 'upcoming', 'active') AND (address LIKE ? OR customer LIKE ?) ORDER BY created_date DESC",
                (f'%{search}%', f'%{search}%')
            ).fetchall()
        else:
            jobs_list = conn.execute("SELECT * FROM jobs WHERE status NOT IN ('complete', 'upcoming', 'active') ORDER BY created_date DESC").fetchall()
    else:
        if search:
            jobs_list = conn.execute("""
                SELECT j.* FROM jobs j
                JOIN job_assignments ja ON j.id = ja.job_id
                WHERE ja.user_id = ? AND (j.address LIKE ? OR j.customer LIKE ?)
                ORDER BY j.created_date DESC
            """, (session['user_id'], f'%{search}%', f'%{search}%')).fetchall()
        else:
            jobs_list = conn.execute("""
                SELECT j.* FROM jobs j
                JOIN job_assignments ja ON j.id = ja.job_id
                WHERE ja.user_id = ?
                ORDER BY j.created_date DESC
            """, (session['user_id'],)).fetchall()
    conn.close()
    # Attach assigned users and note counts
    enriched = []
    for job in jobs_list:
        job_dict = dict(job)
        conn = get_db()
        assigned = conn.execute("""
            SELECT u.username FROM users u
            JOIN job_assignments ja ON u.id = ja.user_id
            WHERE ja.job_id = ?
        """, (job_dict['id'],)).fetchall()
        job_dict['assigned'] = [a['username'] for a in assigned]
        note_count = conn.execute("SELECT COUNT(*) FROM notes WHERE job_id = ?", (job_dict['id'],)).fetchone()[0]
        job_dict['note_count'] = note_count
        # Safe map_link
        job_dict['map_link'] = job_dict.get('map_link') or ''
        conn.close()
        enriched.append(job_dict)
    return render_template('jobs.html', jobs=enriched, search=search)

@app.route('/jobs/completed')
@login_required
def completed_jobs():
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    conn = get_db()
    jobs_list = conn.execute("SELECT * FROM jobs WHERE status = 'complete' ORDER BY created_date DESC").fetchall()
    conn.close()
    enriched = []
    for job in jobs_list:
        job_dict = dict(job)
        conn = get_db()
        assigned = conn.execute("""
            SELECT u.username FROM users u
            JOIN job_assignments ja ON u.id = ja.user_id
            WHERE ja.job_id = ?
        """, (job_dict['id'],)).fetchall()
        job_dict['assigned'] = [a['username'] for a in assigned]
        note_count = conn.execute("SELECT COUNT(*) FROM notes WHERE job_id = ?", (job_dict['id'],)).fetchone()[0]
        job_dict['note_count'] = note_count
        job_dict['map_link'] = job_dict.get('map_link') or ''
        conn.close()
        enriched.append(job_dict)
    return render_template('jobs.html', jobs=enriched, search='', completed=True)

@app.route('/jobs/upcoming')
@login_required
def upcoming_jobs():
    if session.get('role') != 'admin' and not has_permission('create_jobs'):
        flash('You do not have permission to view upcoming jobs', 'warning')
        return redirect(url_for('calendar'))
    conn = get_db()
    # Ensure created_by column exists
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN created_by TEXT")
        conn.commit()
    except:
        pass
    if session.get('role') == 'admin':
        jobs_list = conn.execute("SELECT * FROM jobs WHERE status IN ('upcoming', 'active') ORDER BY created_date DESC").fetchall()
    else:
        # Non-admins see jobs assigned to them OR created by them
        try:
            jobs_list = conn.execute("""
                SELECT DISTINCT j.* FROM jobs j
                LEFT JOIN job_assignments ja ON j.id = ja.job_id
                WHERE j.status IN ('upcoming', 'active')
                  AND (ja.user_id = ? OR j.created_by = ?)
                ORDER BY j.created_date DESC
            """, (session['user_id'], session.get('username', ''))).fetchall()
        except:
            # Fallback if created_by still missing
            jobs_list = conn.execute("""
                SELECT j.* FROM jobs j
                JOIN job_assignments ja ON j.id = ja.job_id
                WHERE ja.user_id = ? AND j.status IN ('upcoming', 'active')
                ORDER BY j.created_date DESC
            """, (session['user_id'],)).fetchall()
    conn.close()
    enriched = []
    for job in jobs_list:
        job_dict = dict(job)
        conn = get_db()
        assigned = conn.execute("""
            SELECT u.username FROM users u
            JOIN job_assignments ja ON u.id = ja.user_id
            WHERE ja.job_id = ?
        """, (job_dict['id'],)).fetchall()
        job_dict['assigned'] = [a['username'] for a in assigned]
        note_count = conn.execute("SELECT COUNT(*) FROM notes WHERE job_id = ?", (job_dict['id'],)).fetchone()[0]
        job_dict['note_count'] = note_count
        job_dict['map_link'] = job_dict.get('map_link') or ''
        conn.close()
        enriched.append(job_dict)
    return render_template('jobs.html', jobs=enriched, search='', upcoming=True)

@app.route('/')
@login_required
def index():
    return redirect(url_for('calendar'))

@app.route('/calendar')
@login_required
def calendar():
    status_filter = request.args.get('status', '')
    view = request.args.get('view', 'month')
    year = int(request.args.get('year', datetime.now().year))
    month = int(request.args.get('month', datetime.now().month))
    conn = get_db()
    if session.get('role') == 'admin':
        query = "SELECT * FROM jobs"
        params = []
        if status_filter:
            query += " WHERE status = ?"
            params.append(status_filter)
        jobs_list = conn.execute(query, params).fetchall()
    else:
        jobs_list = conn.execute("""
            SELECT j.* FROM jobs j
            JOIN job_assignments ja ON j.id = ja.job_id
            WHERE ja.user_id = ? AND j.status != 'upcoming'
        """, (session['user_id'],)).fetchall()
    jobs_data = []
    status_order = {'digging': 1, 'footings': 2, 'walls': 3, 'complete': 4}
    for j in jobs_list:
        jd = dict(j)
        try:
            sched = conn.execute("SELECT schedule_date, status FROM job_schedule WHERE job_id = ?", (jd['id'],)).fetchall()
            jd['schedule'] = sorted([dict(s) for s in sched], key=lambda x: status_order.get(x['status'], 9))
        except:
            jd['schedule'] = []
        jobs_data.append(jd)
    # Build a day-keyed structure for reliable sorting in the template
    from collections import defaultdict
    day_jobs = defaultdict(list)
    for job in jobs_data:
        for s in job.get('schedule', []):
            if s.get('schedule_date'):
                # If the job itself is complete, force the display status to complete
                display_status = 'complete' if job.get('status') == 'complete' else s['status']
                day_jobs[s['schedule_date']].append({
                    'job': job,
                    'status': display_status,
                    'ord': status_order.get(display_status, 9)
                })
    # Pre-sort each day's jobs
    for d in day_jobs:
        day_jobs[d].sort(key=lambda x: x['ord'])
    conn.close()
    # Sort order for display
    status_order = {'digging': 1, 'footings': 2, 'walls': 3}
    # Build calendar weeks for the requested month
    import calendar as cal
    cal.setfirstweekday(6)  # Sunday start
    month_cal = cal.monthcalendar(year, month)
    calendar_weeks = month_cal
    month_name = datetime(year, month, 1).strftime('%B %Y')
    return render_template('calendar.html', jobs=jobs_data, calendar_weeks=calendar_weeks, 
                           month_name=month_name, year=year, month=month, view=view, day_jobs=dict(day_jobs))

@app.route('/calendar.ics')
def calendar_feed():
    conn = get_db()
    jobs = conn.execute("SELECT * FROM jobs WHERE status != 'complete' AND scheduled_date IS NOT NULL AND scheduled_date != ''").fetchall()
    conn.close()
    ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JS53 Technologies//Foundation App//EN"]
    for job in jobs:
        date = job['scheduled_date'].replace('-', '')
        ics.append("BEGIN:VEVENT")
        ics.append(f"UID:job-{job['id']}@mlcrose")
        ics.append(f"DTSTART;VALUE=DATE:{date}")
        ics.append(f"SUMMARY:{job['address']} - {job['status'].title()}")
        ics.append(f"DESCRIPTION:Customer: {job['customer'] or 'N/A'}")
        ics.append("END:VEVENT")
    ics.append("END:VCALENDAR")
    from flask import Response
    return Response("\r\n".join(ics), mimetype="text/calendar")

@app.route('/job/<int:job_id>/schedule', methods=['POST'])
@login_required
def schedule_job(job_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('calendar'))
    date = request.form.get('date', '').strip()
    status = request.form.get('status', 'digging').strip()
    if date and status in ['digging', 'footings', 'walls']:
        conn = get_db()
        # Avoid duplicates
        existing = conn.execute("SELECT id FROM job_schedule WHERE job_id = ? AND schedule_date = ? AND status = ?", 
                                 (job_id, date, status)).fetchone()
        if not existing:
            conn.execute("INSERT INTO job_schedule (job_id, schedule_date, status) VALUES (?, ?, ?)", 
                         (job_id, date, status))
            conn.commit()
        conn.close()
        flash('Added to calendar', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/job/<int:job_id>/schedule/remove/<int:sched_id>', methods=['POST'])
@login_required
def remove_schedule(job_id, sched_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('job_detail', job_id=job_id))
    conn = get_db()
    conn.execute("DELETE FROM job_schedule WHERE id = ? AND job_id = ?", (sched_id, job_id))
    conn.commit()
    conn.close()
    flash('Removed from calendar', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/job/new', methods=['GET', 'POST'])
@login_required
def new_job():
    if session.get('role') != 'admin' and not has_permission('create_jobs'):
        flash('You do not have permission to create jobs', 'warning')
        return redirect(url_for('calendar'))
    conn = get_db()
    # Ensure created_by column exists
    try:
        conn.execute("ALTER TABLE jobs ADD COLUMN created_by TEXT")
        conn.commit()
    except:
        pass
    users = conn.execute("SELECT id, username FROM users WHERE role != 'admin' ORDER BY username").fetchall()
    conn.close()
    if request.method == 'POST':
        address = request.form['address']
        customer = request.form.get('customer', '')
        map_link = request.form.get('map_link', '').strip()
        status = request.form.get('status', 'upcoming')
        conn = get_db()
        cursor = conn.execute("INSERT INTO jobs (address, customer, created_date, map_link, status, created_by) VALUES (?, ?, ?, ?, ?, ?)",
                               (address, customer, datetime.now().strftime('%Y-%m-%d %H:%M'), map_link, status, session.get('username', '')))
        job_id = cursor.lastrowid
        # Assign users
        for uid in request.form.getlist('assign'):
            try:
                conn.execute("INSERT INTO job_assignments (job_id, user_id) VALUES (?, ?)", (job_id, int(uid)))
            except:
                pass
        # Schedule days
        dates = request.form.getlist('schedule_date')
        statuses = request.form.getlist('schedule_status')
        for d, s in zip(dates, statuses):
            if d and s in ['digging', 'footings', 'walls']:
                conn.execute("INSERT INTO job_schedule (job_id, schedule_date, status) VALUES (?, ?, ?)", (job_id, d, s))
        # File uploads
        for f in request.files.getlist('files'):
            if f and f.filename:
                import os
                from werkzeug.utils import secure_filename
                stored = secure_filename(f.filename)
                path = os.path.join(app.config['UPLOAD_FOLDER'], stored)
                f.save(path)
                conn.execute("INSERT INTO files (job_id, filename, stored_name, category, uploaded_by, upload_date) VALUES (?, ?, ?, ?, ?, ?)",
                             (job_id, f.filename, stored, 'other', session.get('username', 'system'), datetime.now().strftime('%Y-%m-%d %H:%M')))
        conn.commit()
        conn.close()
        flash('Job created!', 'success')
        return redirect(url_for('job_detail', job_id=job_id))
    return render_template('new_job.html', users=users)

@app.route('/job/<int:job_id>/status', methods=['POST'])
@login_required
def update_status(job_id):
    new_status = request.form.get('status')
    if new_status in ['upcoming', 'digging', 'footings', 'walls', 'complete']:
        conn = get_db()
        # Record status history with date
        job = conn.execute("SELECT status_history FROM jobs WHERE id = ?", (job_id,)).fetchone()
        history = {}
        if job and job['status_history']:
            try:
                history = json.loads(job['status_history'])
            except:
                history = {}
        history[new_status] = datetime.now().strftime('%Y-%m-%d')
        conn.execute("UPDATE jobs SET status = ?, status_history = ? WHERE id = ?", 
                     (new_status, json.dumps(history), job_id))
        conn.commit()
        conn.close()
        flash('Status updated', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/job/<int:job_id>/map', methods=['POST'])
@login_required
def update_map_link(job_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('job_detail', job_id=job_id))
    map_link = request.form.get('map_link', '').strip()
    conn = get_db()
    conn.execute("UPDATE jobs SET map_link = ? WHERE id = ?", (map_link, job_id))
    conn.commit()
    conn.close()
    flash('Map pin saved', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/job/<int:job_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_job(job_id):
    conn = get_db()
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        conn.close()
        flash('Job not found', 'danger')
        return redirect(url_for('calendar'))
    # Allow admin or the creator
    if session.get('role') != 'admin' and job['created_by'] != session.get('username'):
        conn.close()
        flash('You can only edit jobs you created', 'warning')
        return redirect(url_for('job_detail', job_id=job_id))
    if not job:
        conn.close()
        flash('Job not found', 'danger')
        return redirect(url_for('jobs'))
    if request.method == 'POST':
        address = request.form.get('address', '').strip()
        customer = request.form.get('customer', '').strip()
        if address:
            conn.execute("UPDATE jobs SET address = ?, customer = ? WHERE id = ?", (address, customer, job_id))
            conn.commit()
            flash('Job updated', 'success')
        conn.close()
        return redirect(url_for('job_detail', job_id=job_id))
    conn.close()
    return render_template('edit_job.html', job=job)

@app.route('/job/<int:job_id>/delete', methods=['POST'])
@login_required
def delete_job(job_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('jobs'))
    conn = get_db()
    conn.execute("DELETE FROM job_assignments WHERE job_id = ?", (job_id,))
    conn.execute("DELETE FROM notes WHERE job_id = ?", (job_id,))
    conn.execute("DELETE FROM files WHERE job_id = ?", (job_id,))
    conn.execute("DELETE FROM excavation WHERE job_id = ?", (job_id,))
    conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    conn.commit()
    conn.close()
    flash('Job deleted', 'success')
    return redirect(url_for('jobs'))

@app.route('/job/<int:job_id>/export')
@login_required
def export_job(job_id):
    conn = get_db()
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    notes = conn.execute("SELECT * FROM notes WHERE job_id = ? ORDER BY created_date", (job_id,)).fetchall()
    files = conn.execute("SELECT * FROM files WHERE job_id = ?", (job_id,)).fetchall()
    conn.close()
    if not job:
        return "Job not found", 404
    lines = [
        f"Job: {job['address']}",
        f"Customer: {job['customer'] or 'N/A'}",
        f"Status: {job['status']}",
        f"Created: {job['created_date']}",
        "",
        "=== NOTES & TAKEOFFS ===",
    ]
    for n in notes:
        lines.append(f"\n[{n['created_date']}] {n['username']} ({n['role']})")
        if n['note_text']:
            lines.append(n['note_text'])
        try:
            t = json.loads(n['takeoff_json'] or '{}')
            if any(t.values()):
                lines.append("Takeoff:")
                for k, v in t.items():
                    if v:
                        lines.append(f"  {k}: {v}")
        except:
            pass
    lines.append("\n=== FILES ===")
    for f in files:
        lines.append(f"- {f['category']}: {f['filename']}" + (f" ({f['caption']})" if f['caption'] else ""))
    content = "\n".join(lines)
    from flask import Response
    return Response(
        content,
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment;filename=job_{job_id}_export.txt"}
    )

@app.route('/job/<int:job_id>/assign', methods=['GET', 'POST'])
@login_required
def assign_job(job_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('job_detail', job_id=job_id))
    conn = get_db()
    if request.method == 'POST':
        user_ids = request.form.getlist('user_ids')
        conn.execute("DELETE FROM job_assignments WHERE job_id = ?", (job_id,))
        for uid in user_ids:
            conn.execute("INSERT OR IGNORE INTO job_assignments (job_id, user_id) VALUES (?, ?)", (job_id, uid))
        conn.commit()
        flash('Assignments updated', 'success')
        conn.close()
        return redirect(url_for('job_detail', job_id=job_id))
    users = conn.execute("SELECT id, username, role FROM users WHERE role != 'admin' ORDER BY username").fetchall()
    assigned = [row['user_id'] for row in conn.execute("SELECT user_id FROM job_assignments WHERE job_id = ?", (job_id,)).fetchall()]
    job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    return render_template('assign_job.html', job=job, users=users, assigned=assigned)
@app.route('/job/<int:job_id>')
@login_required
def job_detail(job_id):
    conn = get_db()
    try:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    except:
        # Column missing — force add it
        try:
            conn.execute("ALTER TABLE jobs ADD COLUMN map_link TEXT")
            conn.commit()
        except:
            pass
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not job:
        conn.close()
        flash('Job not found', 'danger')
        return redirect(url_for('jobs'))
    job = dict(job)
    job['map_link'] = job.get('map_link') or ''
    schedule = conn.execute("SELECT * FROM job_schedule WHERE job_id = ? ORDER BY schedule_date", (job_id,)).fetchall()
    job['schedule'] = [dict(s) for s in schedule]
    files = conn.execute("SELECT * FROM files WHERE job_id = ? ORDER BY upload_date DESC", (job_id,)).fetchall()
    notes = conn.execute("SELECT * FROM notes WHERE job_id = ? ORDER BY created_date DESC", (job_id,)).fetchall()
    panels = conn.execute("SELECT * FROM panels WHERE job_id = ? OR status = 'available'", (job_id,)).fetchall()
    excavation = conn.execute("SELECT * FROM excavation WHERE job_id = ?", (job_id,)).fetchone()
    dig_types = conn.execute("SELECT value FROM settings WHERE category = 'dig_type' ORDER BY value").fetchall()
    trucks = conn.execute("SELECT value FROM settings WHERE category = 'truck_type' ORDER BY value").fetchall()
    contractors = conn.execute("SELECT value FROM settings WHERE category = 'contractor' ORDER BY value").fetchall()
    soils = conn.execute("SELECT value FROM settings WHERE category = 'soil_type' ORDER BY value").fetchall()
    conn.close()
    return render_template('job.html', job=job, files=files, notes=notes, panels=panels,
                           excavation=excavation, dig_types=dig_types, trucks=trucks,
                           contractors=contractors, soils=soils)

@app.route('/job/<int:job_id>/upload', methods=['POST'])
@login_required
def upload_file(job_id):
    files = request.files.getlist('files')
    category = request.form.get('category', 'other')
    caption = request.form.get('caption', '').strip()
    uploaded = 0
    conn = get_db()
    for file in files[:6]:
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            unique_name = f"{job_id}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{filename}"
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
            file.save(filepath)
            conn.execute("INSERT INTO files (job_id, filename, stored_name, category, uploaded_by, upload_date, caption) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (job_id, filename, unique_name, category, session['username'], datetime.now().strftime('%Y-%m-%d %H:%M'), caption))
            uploaded += 1
    conn.commit()
    conn.close()
    if uploaded:
        flash(f'{uploaded} file(s) uploaded!', 'success')
    else:
        flash('No valid files selected', 'warning')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/view/<int:file_id>')
@login_required
def view_file(file_id):
    conn = get_db()
    file_rec = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    conn.close()
    if not file_rec or not file_rec['stored_name']:
        flash('File not found', 'danger')
        return redirect(url_for('jobs'))
    return send_from_directory(app.config['UPLOAD_FOLDER'], file_rec['stored_name'], as_attachment=False)

@app.route('/download/<int:file_id>')
@login_required
def download_file(file_id):
    conn = get_db()
    file_rec = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    conn.close()
    if not file_rec or not file_rec['stored_name']:
        flash('File not found', 'danger')
        return redirect(url_for('jobs'))
    return send_from_directory(app.config['UPLOAD_FOLDER'], file_rec['stored_name'], as_attachment=True, download_name=file_rec['filename'])

@app.route('/delete_file/<int:file_id>', methods=['POST'])
@login_required
def delete_file(file_id):
    if session.get('role') != 'admin' and not has_permission('create_jobs'):
        flash('You do not have permission to delete files', 'warning')
        return redirect(url_for('calendar'))
    conn = get_db()
    file_rec = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if not file_rec:
        conn.close()
        flash('File not found', 'danger')
        return redirect(url_for('calendar'))
    job_id = file_rec['job_id']
    # Delete from disk
    try:
        path = os.path.join(app.config['UPLOAD_FOLDER'], file_rec['stored_name'])
        if os.path.exists(path):
            os.remove(path)
    except:
        pass
    conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
    conn.commit()
    conn.close()
    flash('File deleted', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/job/<int:job_id>/note', methods=['POST'])
@login_required
def add_note(job_id):
    note_text = request.form.get('note_text', '')
    heights = request.form.getlist('wall_height')
    lfs = request.form.getlist('wall_lf')
    walls = []
    for h, lf in zip(heights, lfs):
        if h and lf:
            walls.append({'height': h, 'lf': lf})
    takeoff = {
        'footing_lf': request.form.get('footing_lf', ''),
        'walls': walls,
        'concrete_yds': request.form.get('concrete_yds', ''),
        'rebar': request.form.get('rebar', ''),
        'other': request.form.get('other_takeoff', '')
    }
    conn = get_db()
    conn.execute("""INSERT INTO notes (job_id, user_id, username, role, note_text, takeoff_json, created_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                 (job_id, session['user_id'], session['username'], session['role'],
                  note_text, json.dumps(takeoff), datetime.now().strftime('%Y-%m-%d %H:%M')))
    conn.commit()
    conn.close()
    flash('Notes / takeoff saved!', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/note/<int:note_id>/delete', methods=['POST'])
@login_required
def delete_note(note_id):
    conn = get_db()
    note = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not note:
        conn.close()
        flash('Note not found', 'danger')
        return redirect(url_for('calendar'))
    # Allow admin, creator, or users with create_jobs
    if session.get('role') != 'admin' and note['user_id'] != session.get('user_id') and not has_permission('create_jobs'):
        conn.close()
        flash('You cannot delete this note', 'warning')
        return redirect(url_for('job_detail', job_id=note['job_id']))
    job_id = note['job_id']
    conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    conn.commit()
    conn.close()
    flash('Note deleted', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/note/<int:note_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_note(note_id):
    conn = get_db()
    note = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not note:
        conn.close()
        flash('Note not found', 'danger')
        return redirect(url_for('calendar'))
    if session.get('role') != 'admin' and note['user_id'] != session.get('user_id') and not has_permission('create_jobs'):
        conn.close()
        flash('You cannot edit this note', 'warning')
        return redirect(url_for('job_detail', job_id=note['job_id']))
    if request.method == 'POST':
        note_text = request.form.get('note_text', '')
        heights = request.form.getlist('wall_height')
        lfs = request.form.getlist('wall_lf')
        walls = []
        for h, lf in zip(heights, lfs):
            if h and lf:
                walls.append({'height': h, 'lf': lf})
        takeoff = {
            'footing_lf': request.form.get('footing_lf', ''),
            'walls': walls,
            'concrete_yds': request.form.get('concrete_yds', ''),
            'rebar': request.form.get('rebar', ''),
            'other': request.form.get('other_takeoff', '')
        }
        conn.execute("""UPDATE notes SET note_text = ?, takeoff_json = ? WHERE id = ?""",
                     (note_text, json.dumps(takeoff), note_id))
        conn.commit()
        conn.close()
        flash('Note updated', 'success')
        return redirect(url_for('job_detail', job_id=note['job_id']))
    # GET - show edit form
    takeoff = {}
    try:
        takeoff = json.loads(note['takeoff_json'] or '{}')
    except:
        pass
    conn.close()
    return render_template('edit_note.html', note=note, takeoff=takeoff, job_id=note['job_id'])

@app.route('/panels')
@login_required
def panels():
    conn = get_db()
    panels_list = conn.execute("""SELECT p.*, j.address FROM panels p
                                  LEFT JOIN jobs j ON p.job_id = j.id
                                  ORDER BY p.status, p.set_name""").fetchall()
    jobs = conn.execute("SELECT id, address FROM jobs WHERE status = 'active'").fetchall()
    conn.close()
    return render_template('panels.html', panels=panels_list, jobs=jobs)

@app.route('/panel/assign', methods=['POST'])
@login_required
def assign_panel():
    panel_id = request.form['panel_id']
    job_id = request.form.get('job_id') or None
    status = 'in_use' if job_id else 'available'
    conn = get_db()
    conn.execute("UPDATE panels SET job_id = ?, status = ? WHERE id = ?", (job_id, status, panel_id))
    conn.commit()
    conn.close()
    flash('Panel updated!', 'success')
    return redirect(url_for('panels'))

@app.route('/admin/users')
@login_required
def manage_users():
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('jobs'))
    conn = get_db()
    users = conn.execute("SELECT id, username, role, permissions FROM users ORDER BY username").fetchall()
    roles = conn.execute("SELECT value FROM settings WHERE category = 'user_role' ORDER BY value").fetchall()
    conn.close()
    return render_template('users.html', users=users, roles=roles)

@app.route('/admin/users/add', methods=['POST'])
@login_required
def add_user():
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    role = request.form.get('role', 'user')
    perms = {
        'create_jobs': request.form.get('create_jobs') == 'on',
        'assign_jobs': request.form.get('assign_jobs') == 'on',
        'upload_files': request.form.get('upload_files') == 'on',
        'edit_excavation': request.form.get('edit_excavation') == 'on',
        'view_all_jobs': request.form.get('view_all_jobs') == 'on',
        'export': request.form.get('export') == 'on',
    }
    if not username or not password:
        flash('Username and password required', 'warning')
        return redirect(url_for('manage_users'))
    conn = get_db()
    try:
        conn.execute("INSERT INTO users (username, password_hash, role, permissions) VALUES (?, ?, ?, ?)",
                     (username, generate_password_hash(password), role, json.dumps(perms)))
        conn.commit()
        enabled = [k.replace('_', ' ').title() for k, v in perms.items() if v]
        flash(f'User {username} added with: {", ".join(enabled) or "no extra permissions"}', 'success')
    except sqlite3.IntegrityError:
        flash('Username already exists', 'danger')
    conn.close()
    return redirect(url_for('manage_users'))

@app.route('/admin/users/delete/<int:user_id>', methods=['POST'])
@login_required
def delete_user(user_id):
    if session.get('role') != 'admin':
        flash('Admin only', 'warning')
        return redirect(url_for('manage_users'))
    if user_id == session.get('user_id'):
        flash('You cannot delete yourself', 'danger')
        return redirect(url_for('manage_users'))
    conn = get_db()
    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    flash('User deleted', 'success')
    return redirect(url_for('manage_users'))

@app.route('/admin/users/set-password/<int:user_id>', methods=['POST'])
@login_required
def admin_set_password(user_id):
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    new_pass = request.form.get('new_password', '').strip()
    if len(new_pass) < 4:
        flash('Password too short', 'warning')
        return redirect(url_for('manage_users'))
    conn = get_db()
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                 (generate_password_hash(new_pass), user_id))
    conn.commit()
    conn.close()
    flash('Password updated', 'success')
    return redirect(url_for('manage_users'))

@app.route('/admin/users/update-permissions/<int:user_id>', methods=['POST'])
@login_required
def update_permissions(user_id):
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    perms = {
        'create_jobs': request.form.get('create_jobs') == 'on',
        'assign_jobs': request.form.get('assign_jobs') == 'on',
        'upload_files': request.form.get('upload_files') == 'on',
        'edit_excavation': request.form.get('edit_excavation') == 'on',
        'view_all_jobs': request.form.get('view_all_jobs') == 'on',
        'export': request.form.get('export') == 'on',
    }
    conn = get_db()
    conn.execute("UPDATE users SET permissions = ? WHERE id = ?", (json.dumps(perms), user_id))
    conn.commit()
    conn.close()
    enabled = [k.replace('_', ' ').title() for k, v in perms.items() if v]
    flash(f'Permissions updated: {", ".join(enabled) or "none"}', 'success')
    return redirect(url_for('manage_users'))

@app.route('/admin/users/change-role/<int:user_id>', methods=['POST'])
@login_required
def change_role(user_id):
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    new_role = request.form.get('role')
    conn = get_db()
    conn.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, user_id))
    conn.commit()
    conn.close()
    flash('Role updated', 'success')
    return redirect(url_for('manage_users'))

@app.route('/job/<int:job_id>/excavation', methods=['POST'])
@login_required
def save_excavation(job_id):
    conn = get_db()
    data = (
        request.form.get('elevations', ''),
        request.form.get('dig_time', ''),
        request.form.get('equipment', ''),
        request.form.get('dig_type', ''),
        request.form.get('garage_jump', ''),
        request.form.get('hauling_contractor', ''),
        request.form.get('hauling_hours', ''),
        request.form.get('hauling_truck', ''),
        request.form.get('hauling_notes', ''),
        request.form.get('soil_type', ''),
        request.form.get('subsurface', ''),
        request.form.get('notes', ''),
        job_id
    )
    existing = conn.execute("SELECT id FROM excavation WHERE job_id = ?", (job_id,)).fetchone()
    if existing:
        conn.execute("""UPDATE excavation SET elevations=?, dig_time=?, equipment=?, dig_type=?, garage_jump=?,
                        hauling_contractor=?, hauling_hours=?, hauling_truck=?, hauling_notes=?, soil_type=?, subsurface=?, notes=?
                        WHERE job_id=?""", data)
    else:
        conn.execute("""INSERT INTO excavation (elevations, dig_time, equipment, dig_type, garage_jump,
                        hauling_contractor, hauling_hours, hauling_truck, hauling_notes, soil_type, subsurface, notes, job_id)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", data)
    conn.commit()
    conn.close()
    flash('Excavation saved', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

@app.route('/admin/settings')
@login_required
def settings():
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    conn = get_db()
    options = conn.execute("SELECT * FROM settings ORDER BY category, value").fetchall()
    conn.close()
    return render_template('settings.html', options=options)

@app.route('/admin/settings/add', methods=['POST'])
@login_required
def add_setting():
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    category = request.form.get('category')
    value = request.form.get('value', '').strip()
    if category and value:
        conn = get_db()
        conn.execute("INSERT INTO settings (category, value) VALUES (?, ?)", (category, value))
        conn.commit()
        conn.close()
        flash('Option added', 'success')
    return redirect(url_for('settings'))

@app.route('/admin/settings/delete/<int:opt_id>', methods=['POST'])
@login_required
def delete_setting(opt_id):
    if session.get('role') != 'admin':
        return redirect(url_for('jobs'))
    conn = get_db()
    conn.execute("DELETE FROM settings WHERE id = ?", (opt_id,))
    conn.commit()
    conn.close()
    flash('Option removed', 'success')
    return redirect(url_for('settings'))

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=True)
