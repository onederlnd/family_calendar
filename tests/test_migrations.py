"""Upgrading an existing database must never lose family data."""

import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.config import PROJECT_ROOT
from app.db import make_engine
from app.migrate import upgrade_database


def alembic_config(url: str) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def test_upgrade_keeps_events_and_their_members(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "ff75d814366a")  # step 3: events, before Google sync
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO household (id, name, timezone, created_at, data_version) VALUES (1,'F','UTC','2026-01-01',0)")
        conn.execute("INSERT INTO member (id, household_id, name, color, role, failed_attempts, sort_order, active, created_at)"
                     " VALUES (1,1,'Sam','#2563eb','kid',0,0,1,'2026-01-01')")
        conn.execute("INSERT INTO event (id, household_id, title, all_day, start_date, end_date, created_at, updated_at)"
                     " VALUES (1,1,'Piano',1,'2027-01-01','2027-01-02','2026-01-01','2026-01-01')")
        conn.execute("INSERT INTO event_member (event_id, member_id) VALUES (1,1)")

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT title, needs_push, deleted FROM event").fetchall() == [("Piano", 0, 0)]
        assert conn.execute("SELECT event_id, member_id FROM event_member").fetchall() == [(1, 1)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_failed_schema_change_is_rolled_back(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'x.db'}")
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE half_done (id INTEGER)"))
            raise RuntimeError("migration failed halfway")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name FROM sqlite_master WHERE name='half_done'")).fetchall() == []


def test_existing_household_gets_starter_lists(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "f7654abef3d5")  # step 5: before lists
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO household (id, name, timezone, created_at, data_version) VALUES (1,'F','UTC','2026-01-01',0)")

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT name FROM family_list ORDER BY sort_order").fetchall() == [("Groceries",), ("To-do",)]


def test_existing_chores_keep_their_person(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "18884de7d173")  # before chores for several people
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        INSERT INTO household (id,name,timezone,created_at,data_version) VALUES (1,'F','UTC','2026-01-01',0);
        INSERT INTO member (id,household_id,name,color,role,failed_attempts,sort_order,active,created_at)
          VALUES (1,1,'Sam','#2563eb','kid',0,0,1,'2026-01-01'), (2,1,'Kim','#7c3aed','kid',0,1,1,'2026-01-01');
        INSERT INTO chore (id,household_id,title,reward_cents,assignee_id,schedule,weekdays,active,created_at)
          VALUES (1,1,'Feed dog',100,1,'daily','',1,'2026-01-01'), (2,1,'Rake',500,NULL,'daily','',1,'2026-01-01');
        INSERT INTO chore_instance (id,chore_id,day,reward_cents,status,done_by_id)
          VALUES (10,1,'2026-12-10',100,'approved',1), (11,2,'2026-12-10',500,'approved',2);
        INSERT INTO ledger_entry (id,member_id,amount_cents,kind,note,chore_instance_id,created_at)
          VALUES (1,1,100,'chore','Feed dog',10,'2026-12-10');
        """)

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT chore_id, member_id FROM chore_member").fetchall() == [(1, 1)]
        assert conn.execute("SELECT id, member_id FROM chore_instance ORDER BY id").fetchall() == [(10, 1), (11, None)]
        assert conn.execute("SELECT chore_instance_id FROM ledger_entry").fetchall() == [(10,)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        indexes = [r[1] for r in conn.execute("PRAGMA index_list(chore_instance)")]
        assert "ix_chore_instance_day" in indexes


def test_old_welcome_boxes_merge_into_good_to_know(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "ffce03a414f8")  # before the Guests screen was slimmed
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO household (id, name, timezone, created_at, data_version, welcome_message, where_things,"
                     " pet_notes) VALUES (1,'F','UTC','2026-01-01',0,'Hi!','Towels: hall closet','Feed the cat')")
        conn.execute("INSERT INTO guest_note (household_id, text, seen, created_at) VALUES (1,'thanks',0,'2026-01-01')")

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT good_to_know FROM household").fetchone()[0] == (
            "Hi!\n\nWhere things are:\nTowels: hall closet\n\nPets:\nFeed the cat")
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='guest_note'").fetchall() == []

    command.downgrade(alembic_config(url), "ffce03a414f8")  # and back, keeping the text
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT where_things FROM household").fetchone()[0].startswith("Hi!")


def test_first_family_jar_starts_empty(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "50cb79be21a9")  # before stars
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        INSERT INTO household (id,name,timezone,created_at,data_version) VALUES (1,'F','UTC','2026-01-01',0);
        INSERT INTO member (id,household_id,name,color,role,failed_attempts,sort_order,active,created_at)
          VALUES (1,1,'Sam','#2563eb','kid',0,0,1,'2026-01-01'), (2,1,'Mom','#2f6f5e','parent',0,1,1,'2026-01-01');
        INSERT INTO chore (id,household_id,title,reward_cents,schedule,weekdays,active,created_at)
          VALUES (1,1,'Feed dog',0,'daily','',1,'2026-01-01');
        INSERT INTO chore_instance (id,chore_id,day,member_id,reward_cents,status,done_by_id) VALUES
          (10,1,'2026-12-09',1,0,'approved',1), (11,1,'2026-12-10',1,0,'done',1),
          (12,1,'2026-12-11',1,0,'todo',NULL), (13,1,'2026-12-10',NULL,0,'done',2);
        INSERT INTO routine_step (id,household_id,title,period,sort_order,created_at)
          VALUES (1,1,'Brush teeth','both',0,'2026-01-01');
        INSERT INTO routine_check (step_id,member_id,day,period) VALUES
          (1,1,'2026-12-10','morning'), (1,1,'2026-12-10','bedtime'), (1,2,'2026-12-10','morning');
        """)

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        # Sam's 2 chores and 2 routine ticks count; the parent's don't, nor the undone chore.
        assert conn.execute("SELECT jar_base, jar_goal, stars_on FROM household").fetchone() == (4, 100, 1)
        assert conn.execute("SELECT stars FROM chore").fetchone() == (1,)


def test_existing_routine_steps_get_pictures(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "d0177151b7a9")  # before routine step pictures
    with sqlite3.connect(db) as conn:
        conn.executescript("""
        INSERT INTO household (id,name,timezone,created_at,data_version) VALUES (1,'F','UTC','2026-01-01',0);
        INSERT INTO routine_step (id,household_id,title,period,sort_order,created_at)
          VALUES (1,1,'Brush teeth','both',0,'2026-01-01'), (2,1,'Practice violin','morning',1,'2026-01-01');
        """)

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT title, icon FROM routine_step ORDER BY id").fetchall() == [
            ("Brush teeth", "🪥"), ("Practice violin", "")]


def test_existing_household_gets_a_midnight_morning_start(tmp_path):
    db = tmp_path / "old.db"
    url = f"sqlite:///{db}"
    command.upgrade(alembic_config(url), "b3e9c41d7a52")  # before the morning start time
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO household (id,name,timezone,created_at,data_version,morning_until,bedtime_from) "
                     "VALUES (1,'F','UTC','2026-01-01',0,'09:00','19:00')")

    upgrade_database(url)

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT morning_from, morning_until, bedtime_from FROM household").fetchall() == [
            ("00:00", "09:00", "19:00")]
