"""Where a production server finds the app: gunicorn wsgi:app"""

import os

from server import app, connect_to_db

connect_to_db(app, os.environ.get('DATABASE_URL'))
