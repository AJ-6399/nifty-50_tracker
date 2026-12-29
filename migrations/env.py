from alembic import context
from sqlalchemy import create_engine

from nifty_app.config import database_url
from nifty_app.db import Base

with create_engine(database_url()).connect() as connection:  # Alembic runs this file for every migration command
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)  # compares the tables in db.py with the real database
    with context.begin_transaction():  # all changes succeed together or not at all
        context.run_migrations()
