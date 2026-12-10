"""Create the first web administrator in a fresh Office Management database.
Usage: python scripts/create_admin.py <email> <full_name>
"""
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.database import get_connection
from app.security import hash_password

if len(sys.argv) != 3:
    raise SystemExit('Usage: python scripts/create_admin.py <email> <full_name>')

email = sys.argv[1].strip().lower()
full_name = sys.argv[2].strip()
if not email or not full_name:
    raise SystemExit('Email and full name are required')
password = getpass('New password (minimum 12 characters): ')
password_confirm = getpass('Confirm password: ')
if len(password) < 12:
    raise SystemExit('Password must be at least 12 characters')
if password != password_confirm:
    raise SystemExit('Passwords do not match')
password_digest = hash_password(password)

with get_connection() as conn:
    organization = conn.execute('SELECT id FROM organizations ORDER BY id LIMIT 1').fetchone()
    if not organization:
        raise SystemExit('No organization found. Apply the database migration first.')
    user = conn.execute(
        '''INSERT INTO users (full_name, email, password_hash, role, organization_id)
           VALUES (%s, %s, %s, 'admin', %s)
           RETURNING id, organization_id''',
        (full_name, email, password_digest, organization['id']),
    ).fetchone()
    conn.execute(
        '''INSERT INTO user_roles (user_id, role_id, organization_id)
           SELECT %s, id, %s FROM roles WHERE name = 'company_admin'
           ON CONFLICT DO NOTHING''',
        (user['id'], user['organization_id']),
    )
print(f"Administrator created successfully (user ID: {user['id']}).")
