from flask import Flask, render_template, request, redirect, url_for, session, send_from_directory, flash
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import os
from datetime import datetime
import json

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'foundation-app-secret-key-change-me')
DATA_DIR = os.environ.get('DATA_DIR', '/var/data')
if not os.path.exists(DATA_DIR):
    DATA_DIR = '.'
app.config['UPLOAD_FOLDER'] = os.path.join(DATA_DIR, 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'heic', 'dwg', 'dxf', 'txt', 'doc', 'docx'}

@app.template_filter('fromjson')
def fromjson_filter(s):
    try:
        return json.loads(s or '{}')
    except:
        return {}

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

def get_db():
    db_path = os.path.join(DATA_DIR, 'foundation.db')
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        address TEXT NOT NULL,
        customer TEXT,
        created_date TEXT,
        status TEXT DEFAULT 'active'
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER,
        filename TEXT,
        stored_name TEXT,
        category TEXT,
        uploaded_by TEXT,
        upload_date TEXT,
        caption TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER,
        user_id INTEGER,
        username TEXT,
        role TEXT,
        note_text TEXT,
        takeoff_json TEXT,
        created_date TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS panels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        set_name TEXT NOT NULL,
        panel_type TEXT,
        status TEXT DEFAULT 'available',
        job_id INTEGER,
        notes TEXT,
        FOREIGN KEY (job_id) REFERENCES jobs(id)
    )''')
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
    )''')    c.execute("SELECT COUNT(*) FROM users")
    if c.fetchone()[0] == 0:
        users = [
            ('admin', generate_password_hash('admin123'), 'admin'),
            ('footing1', generate_password_hash('footing'), 'footing'),
            ('wall1', generate_password_hash('wall'), 'wall'),
        ]
        c.executemany("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", users)
        panels = [
            ('Set A - Footing', 'footing', 'available', None, ''),
            ('Set B - Wall 8ft', 'wall', 'available', None, ''),
            ('Set C - Wall 4ft', 'wall', 'available', None, ''),
        ]
        c.executemany("INSERT INTO panels (set_name, panel_type, status, job_id, notes) VALUES (?, ?, ?, ?, ?)", panels)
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
    conn.commit()
    conn.close()
    try:
        conn = get_db()
        conn.execute("ALTER TABLE files ADD COLUMN caption TEXT")
        conn.commit()
        conn.close()
    except:
        pass

init_db()

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def login_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

@app.route('/')
def index():
    if 'user_id' not in session:
        return redirect(@app.route('/job/new', methods=['GET', 'POST'])
@login_required
def new_job():
    if session.get('role') != 'admin':
        flash('Only admin can create jobs', 'warning')
        return redirect(url_for('jobs'))
    if request.method == 'POST':
        address = request.form['address']
        customer = request.form.get('customer', '')
        conn = get_db()
        conn.execute("INSERT INTO jobs (address, customer, created_date) VALUES (?, ?, ?)",
                     (address, customer, datetime.now().strftime('%Y-%m-%d %H:%M')))
        conn.commit()
        conn.close()
        flash('Job created!', 'success')
        return redirect(url_for('jobs'))
    return render_template('new_job.html')

@app.route('/job/<int:job_id>/status', methods=['POST'])
@login_required
def update_status(job_id):
    new_status = request.form.get('status')
    if new_status in ['active', 'started', 'footings_done', 'walls_done', 'complete']:
        conn = get_db()
        conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (new_status, job_id))
        conn.commit()
        conn.close()
        flash('Status updated', 'success')
    return redirect(url_for('job_detail', job_id=job_id))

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

@app.route('/@app.route('/download/<int:file_id>')
@login_required
def download_file(file_id):
    conn = get_db()
    file_rec = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    conn.close()
    if not file_rec or not file_rec['stored_name']:
        flash('File not found', 'danger')
        return redirect(url_for('jobs'))
    return send_from_directory(app.config['UPLOAD_FOLDER'], file_rec['stored_name'], as_attachment=True, download_name=file_rec['filename'])

@app.route('/job/<int:job_id>/note', methods=['POST'])
@login_required
def add_note(job_id):
    note_text = request.form.get('note_text', '')
    takeoff = {
        'footing_lf': request.form.get('footing_lf', ''),
        'wall_sf': request.form.get('wall_sf', ''),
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
    conn.close
