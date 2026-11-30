"""Schema and database-level guarantees (constraints the app relies on)."""
import sqlite3

import pytest


def test_schema_tables(db):
    names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "invite_codes", "jobs", "credit_ledger", "payments"} <= names


def test_wal_mode_enabled(db):
    assert db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_age_confirmation_required(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO users(email,password_hash,age_confirmed) VALUES('b@x.com','h',0)")


def test_email_unique_case_insensitive(db, make_user):
    make_user("Same@Test.local")
    with pytest.raises(sqlite3.IntegrityError):
        make_user("same@test.local")


def test_invite_code_single_use(db, make_user):
    a, b = make_user(), make_user()
    db.execute("INSERT INTO invite_codes(code) VALUES('A'),('B')")
    db.execute("UPDATE invite_codes SET used_by=? WHERE code='A'", (a,))
    with pytest.raises(sqlite3.IntegrityError):  # one user cannot consume two codes
        db.execute("UPDATE invite_codes SET used_by=? WHERE code='B'", (a,))
    db.execute("UPDATE invite_codes SET used_by=? WHERE code='B'", (b,))


def test_ledger_job_charged_once(db, make_user):
    uid = make_user()
    job = db.execute("INSERT INTO jobs(user_id,mode,kind) VALUES(?,'clip','transcribe')", (uid,)).lastrowid
    db.execute("INSERT INTO credit_ledger(user_id,delta,reason,job_id) VALUES(?,-5,'job',?)", (uid, job))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO credit_ledger(user_id,delta,reason,job_id) VALUES(?,-5,'job',?)", (uid, job))


def test_ledger_payment_credited_once(db, make_user):
    uid = make_user()
    pay = db.execute(
        "INSERT INTO payments(user_id,pack,credits,amount_paise,razorpay_order_id) VALUES(?,'small',100,19900,'order_1')",
        (uid,),
    ).lastrowid
    db.execute("INSERT INTO credit_ledger(user_id,delta,reason,payment_id) VALUES(?,100,'purchase',?)", (uid, pay))
    with pytest.raises(sqlite3.IntegrityError):  # webhook replay must not add credits twice
        db.execute("INSERT INTO credit_ledger(user_id,delta,reason,payment_id) VALUES(?,100,'purchase',?)", (uid, pay))


def test_job_status_and_mode_are_constrained(db, make_user):
    uid = make_user()
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO jobs(user_id,mode,kind) VALUES(?,'video','x')", (uid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO jobs(user_id,mode,kind,status) VALUES(?,'clip','x','weird')", (uid,))
