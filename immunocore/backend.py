"""ImmunoCore BACKEND - everything behind the screen, in one file.

ImmunoCore is an immunization management system: patient registry, vaccination
records, stock with expiry tracking, due/overdue worklists, coverage reports,
certificates, user accounts with roles, and a full audit trail.

What this file contains
-----------------------
 1. SQL embedded         schema, triggers, views, STORED PROCEDURES, sample data (nothing to run by hand)
 2. Configuration        DbConfig, Preferences, logging
 3. Security             password hashing, roles and permissions
 4. DatabaseManager      connects, CREATES THE DATABASE IF MISSING, applies migrations
 5. Domain models (OOP)  Person -> Patient -> ChildPatient, HealthWorker, UserAccount,
                         Facility, Vaccine, StockBatch, VaccinationRecord
 6. Business logic       due-list and coverage calculations, CSV import (pure Python)
 7. Services             Auth, Patients, Vaccinations, Stock, Admin, Reports
 8. ImmunoCoreBackend    one facade object used by frontend.py
 9. Command line         python backend.py --help

Environment variables (all optional):
    IMMUNO_DB_HOST (localhost)  IMMUNO_DB_PORT (5432)  IMMUNO_DB_NAME (immunocore)
    IMMUNO_DB_USER (postgres)   IMMUNO_DB_PASSWORD     IMMUNO_SEED_SAMPLE (1)
    IMMUNO_HOME  folder for the log file and saved preferences (~/.immunocore)
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import sys
import zipfile
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html import escape
from logging.handlers import RotatingFileHandler
from pathlib import Path

try:                                          # the program tells you what to install
    import psycopg2
    from psycopg2 import sql as pgsql
    from psycopg2.extras import RealDictCursor
except ImportError:                           # pragma: no cover
    psycopg2 = pgsql = RealDictCursor = None

APP_NAME = "ImmunoCore"
APP_TITLE = "ImmunoCore - Immunization Management System"
APP_VERSION = "2.0.0"
MAINTENANCE_DB = "postgres"                   # always exists; used only to CREATE DATABASE

log = logging.getLogger("immunocore")


# =====================================================================
# 1. EMBEDDED SQL  (generated from database/*.sql - see database/ folder)
# =====================================================================
SCHEMA_V1_SQL = r"""
-- =====================================================================
-- ImmunoCore - Immunization Management System
-- Database schema, migration 1 (PostgreSQL 12+)
--
-- The program applies this script AUTOMATICALLY the first time it starts,
-- so running it by hand is optional (useful for demos in pgAdmin / psql).
-- Everything below runs in ONE transaction: it is all-or-nothing.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Settings (changeable by an administrator inside the program)
-- ---------------------------------------------------------------------
CREATE TABLE app_setting (
    key         VARCHAR(60)  PRIMARY KEY,
    value       TEXT         NOT NULL,
    description VARCHAR(250),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

INSERT INTO app_setting (key, value, description) VALUES
 ('org_name',                    'Immunization Programme', 'Name printed on certificates and reports'),
 ('guardian_required_under_age', '18',    'Patients younger than this need a guardian name (0 = never required)'),
 ('enforce_schedule',            'true',  'Block doses that break dose order or minimum interval (a clinician can override with a reason)'),
 ('allow_without_stock',         'false', 'Allow recording a dose when no stock batch is available'),
 ('low_stock_threshold',         '10',    'Stock below this number of doses is flagged LOW'),
 ('expiry_warning_days',         '30',    'Batches expiring within this many days are flagged'),
 ('due_soon_days',               '14',    'Doses due within this many days are listed as "Due soon"'),
 ('idle_timeout_minutes',        '15',    'Lock the screen after this many idle minutes (0 = never)');

CREATE FUNCTION fn_setting_int(p_key TEXT, p_default INT) RETURNS INT
LANGUAGE sql STABLE AS
$$ SELECT COALESCE((SELECT value::INT FROM app_setting WHERE key = p_key), p_default) $$;

CREATE FUNCTION fn_setting_bool(p_key TEXT, p_default BOOLEAN) RETURNS BOOLEAN
LANGUAGE sql STABLE AS
$$ SELECT COALESCE((SELECT lower(value) IN ('1','true','yes','on','t') FROM app_setting WHERE key = p_key), p_default) $$;

-- The program tells the database who is logged in (SET LOCAL app.user_id)
CREATE FUNCTION fn_current_user_id() RETURNS INT
LANGUAGE sql STABLE AS
$$ SELECT NULLIF(current_setting('app.user_id', true), '')::INT $$;

CREATE FUNCTION fn_age_years(p_dob DATE, p_on DATE DEFAULT CURRENT_DATE) RETURNS INT
LANGUAGE sql STABLE AS
$$ SELECT EXTRACT(YEAR FROM age(p_on::timestamp, p_dob::timestamp))::INT $$;

-- ---------------------------------------------------------------------
-- 2. Facilities, users, health workers
-- ---------------------------------------------------------------------
CREATE TABLE facility (
    facility_id SERIAL       PRIMARY KEY,
    name        VARCHAR(120) NOT NULL UNIQUE,
    district    VARCHAR(60)  NOT NULL,
    address     VARCHAR(200),
    phone       VARCHAR(30),
    is_active   BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE app_user (
    user_id              SERIAL       PRIMARY KEY,
    username             VARCHAR(40)  NOT NULL,
    full_name            VARCHAR(100) NOT NULL,
    role                 VARCHAR(20)  NOT NULL
                         CHECK (role IN ('Admin','Clinician','Vaccinator','Clerk','Viewer')),
    password_hash        TEXT         NOT NULL,
    facility_id          INT          REFERENCES facility(facility_id) ON DELETE SET NULL,
    is_active            BOOLEAN      NOT NULL DEFAULT TRUE,
    must_change_password BOOLEAN      NOT NULL DEFAULT FALSE,
    failed_attempts      INT          NOT NULL DEFAULT 0,
    locked_until         TIMESTAMPTZ,
    last_login           TIMESTAMPTZ,
    created_at           TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_user_username ON app_user (lower(username));

CREATE TABLE health_worker (
    worker_id      SERIAL       PRIMARY KEY,
    full_name      VARCHAR(100) NOT NULL,
    role           VARCHAR(40)  NOT NULL,          -- free text: Nurse, Doctor, CHO, ...
    phone          VARCHAR(25),
    license_number VARCHAR(40),
    facility_id    INT          NOT NULL REFERENCES facility(facility_id),
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------
-- 3. Patients
-- ---------------------------------------------------------------------
CREATE TABLE patient (
    patient_id     SERIAL       PRIMARY KEY,
    first_name     VARCHAR(60)  NOT NULL,
    last_name      VARCHAR(60)  NOT NULL,
    date_of_birth  DATE         NOT NULL CHECK (date_of_birth <= CURRENT_DATE),
    gender         CHAR(1)      NOT NULL CHECK (gender IN ('M','F','O')),
    phone          VARCHAR(25),
    email          VARCHAR(120),
    national_id    VARCHAR(40),
    guardian_name  VARCHAR(100),
    guardian_phone VARCHAR(25),
    district       VARCHAR(60),
    address        VARCHAR(200),
    notes          TEXT,
    facility_id    INT          REFERENCES facility(facility_id) ON DELETE SET NULL,
    is_archived    BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_patient_national_id ON patient (national_id) WHERE national_id IS NOT NULL;
CREATE INDEX idx_patient_last_name  ON patient (lower(last_name));
CREATE INDEX idx_patient_first_name ON patient (lower(first_name));
CREATE INDEX idx_patient_district   ON patient (district);

-- ---------------------------------------------------------------------
-- 4. Vaccines and the schedule rules attached to them
-- ---------------------------------------------------------------------
CREATE TABLE vaccine (
    vaccine_id                SERIAL      PRIMARY KEY,
    name                      VARCHAR(80) NOT NULL UNIQUE,
    disease                   VARCHAR(150),
    manufacturer              VARCHAR(80),
    route                     VARCHAR(30),
    doses_required            INT         NOT NULL CHECK (doses_required >= 1),
    max_doses                 INT         NOT NULL CHECK (max_doses >= 1),   -- > doses_required allows boosters
    min_interval_days         INT         NOT NULL DEFAULT 0 CHECK (min_interval_days >= 0),        -- enforced
    recommended_interval_days INT         NOT NULL DEFAULT 0 CHECK (recommended_interval_days >= 0), -- used for due dates
    first_dose_age_days       INT         NOT NULL DEFAULT 0 CHECK (first_dose_age_days >= 0),
    max_start_age_days        INT         CHECK (max_start_age_days >= 0),    -- NULL = no age limit
    is_routine                BOOLEAN     NOT NULL DEFAULT FALSE,             -- appears in the Due & Overdue list
    is_active                 BOOLEAN     NOT NULL DEFAULT TRUE,
    notes                     VARCHAR(300),
    CHECK (max_doses >= doses_required)
);

-- ---------------------------------------------------------------------
-- 5. Stock: batches (lots) with expiry dates, plus a movement ledger
-- ---------------------------------------------------------------------
CREATE TABLE stock_batch (
    batch_id     SERIAL      PRIMARY KEY,
    facility_id  INT         NOT NULL REFERENCES facility(facility_id),
    vaccine_id   INT         NOT NULL REFERENCES vaccine(vaccine_id),
    batch_number VARCHAR(40) NOT NULL,
    expiry_date  DATE        NOT NULL,
    quantity     INT         NOT NULL CHECK (quantity >= 0),
    received_on  DATE        NOT NULL DEFAULT CURRENT_DATE,
    supplier     VARCHAR(80),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (facility_id, vaccine_id, batch_number)
);
CREATE INDEX idx_batch_lookup ON stock_batch (facility_id, vaccine_id, expiry_date);

CREATE TABLE stock_movement (
    movement_id BIGSERIAL   PRIMARY KEY,
    batch_id    INT         NOT NULL REFERENCES stock_batch(batch_id),
    change_qty  INT         NOT NULL,
    reason      VARCHAR(20) NOT NULL
                CHECK (reason IN ('received','administered','voided_dose','adjustment','discarded')),
    record_id   INT,
    note        VARCHAR(200),
    user_id     INT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_movement_batch ON stock_movement (batch_id, created_at);

-- ---------------------------------------------------------------------
-- 6. Vaccination records (never deleted - they are VOIDED with a reason)
-- ---------------------------------------------------------------------
CREATE TABLE vaccination_record (
    record_id         SERIAL       PRIMARY KEY,
    patient_id        INT          NOT NULL REFERENCES patient(patient_id) ON DELETE RESTRICT,
    vaccine_id        INT          NOT NULL REFERENCES vaccine(vaccine_id),
    worker_id         INT          NOT NULL REFERENCES health_worker(worker_id),
    facility_id       INT          NOT NULL REFERENCES facility(facility_id),   -- filled by trigger from the worker
    batch_id          INT          REFERENCES stock_batch(batch_id),
    batch_number      VARCHAR(40),
    dose_number       INT          NOT NULL CHECK (dose_number >= 1),
    date_administered DATE         NOT NULL DEFAULT CURRENT_DATE CHECK (date_administered <= CURRENT_DATE),
    site              VARCHAR(30),
    notes             VARCHAR(300),
    override_reason   VARCHAR(300),
    status            VARCHAR(10)  NOT NULL DEFAULT 'valid' CHECK (status IN ('valid','voided')),
    voided_reason     VARCHAR(300),
    void_restock      BOOLEAN      NOT NULL DEFAULT FALSE,
    voided_by         INT,
    voided_at         TIMESTAMPTZ,
    recorded_by       INT,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT now()
);
-- one VALID record per patient / vaccine / dose number (voided ones free the slot)
CREATE UNIQUE INDEX uq_dose_once ON vaccination_record (patient_id, vaccine_id, dose_number) WHERE status = 'valid';
CREATE INDEX idx_record_patient ON vaccination_record (patient_id, vaccine_id);
CREATE INDEX idx_record_date    ON vaccination_record (date_administered);

CREATE TABLE adverse_event (
    event_id    SERIAL       PRIMARY KEY,
    record_id   INT          NOT NULL REFERENCES vaccination_record(record_id) ON DELETE RESTRICT,
    onset_date  DATE         NOT NULL,
    severity    VARCHAR(10)  NOT NULL CHECK (severity IN ('Mild','Moderate','Severe')),
    description VARCHAR(500) NOT NULL,
    outcome     VARCHAR(20)  NOT NULL DEFAULT 'Unknown'
                CHECK (outcome IN ('Recovered','Recovering','Not recovered','Hospitalized','Fatal','Unknown')),
    reported_by INT,
    reported_at TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE TABLE certificate (
    certificate_id SERIAL      PRIMARY KEY,
    patient_id     INT         NOT NULL REFERENCES patient(patient_id) ON DELETE CASCADE,
    code           VARCHAR(20) NOT NULL UNIQUE,
    issued_by      INT,
    issued_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
    audit_id   BIGSERIAL   PRIMARY KEY,
    table_name VARCHAR(40) NOT NULL,
    action     VARCHAR(20) NOT NULL,
    row_id     INT,
    user_id    INT,
    username   VARCHAR(40),
    old_data   JSONB,
    new_data   JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_audit_time  ON audit_log (created_at DESC);
CREATE INDEX idx_audit_table ON audit_log (table_name, row_id);

-- ---------------------------------------------------------------------
-- 7. Trigger functions
-- ---------------------------------------------------------------------

-- 7.1 Patient rules: trimmed names, guardian for young patients (age is a setting)
CREATE FUNCTION trg_patient_validate() RETURNS TRIGGER
LANGUAGE plpgsql AS
$$
DECLARE
    v_limit INT := fn_setting_int('guardian_required_under_age', 18);
BEGIN
    NEW.first_name := BTRIM(NEW.first_name);
    NEW.last_name  := BTRIM(NEW.last_name);
    IF NEW.date_of_birth > CURRENT_DATE THEN
        RAISE EXCEPTION 'Date of birth cannot be in the future.';
    END IF;
    IF v_limit > 0
       AND fn_age_years(NEW.date_of_birth) < v_limit
       AND COALESCE(BTRIM(NEW.guardian_name), '') = '' THEN
        RAISE EXCEPTION 'A guardian name is required for patients under % years old.', v_limit;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        NEW.updated_at := now();
    END IF;
    RETURN NEW;
END;
$$;

-- 7.2 New vaccination: validates the dose, picks the stock batch, reduces stock
CREATE FUNCTION trg_record_before_insert() RETURNS TRIGGER
LANGUAGE plpgsql AS
$$
DECLARE
    v_vac      vaccine%ROWTYPE;
    v_pat      patient%ROWTYPE;
    v_wrk      health_worker%ROWTYPE;
    v_batch    stock_batch%ROWTYPE;
    v_prev     DATE;
    v_enforce  BOOLEAN := fn_setting_bool('enforce_schedule', TRUE);
    v_override BOOLEAN := COALESCE(BTRIM(NEW.override_reason), '') <> '';
BEGIN
    SELECT * INTO v_pat FROM patient WHERE patient_id = NEW.patient_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'The selected patient does not exist.'; END IF;
    SELECT * INTO v_vac FROM vaccine WHERE vaccine_id = NEW.vaccine_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'The selected vaccine does not exist.'; END IF;
    SELECT * INTO v_wrk FROM health_worker WHERE worker_id = NEW.worker_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'The selected health worker does not exist.'; END IF;

    IF v_pat.is_archived THEN
        RAISE EXCEPTION 'This patient is archived. Restore the patient before recording vaccinations.';
    END IF;
    IF NOT v_vac.is_active THEN
        RAISE EXCEPTION '% is not an active vaccine.', v_vac.name;
    END IF;
    IF NOT v_wrk.is_active THEN
        RAISE EXCEPTION '% is not an active health worker.', v_wrk.full_name;
    END IF;

    NEW.facility_id := COALESCE(NEW.facility_id, v_wrk.facility_id);
    NEW.status      := 'valid';
    NEW.recorded_by := COALESCE(NEW.recorded_by, fn_current_user_id());

    IF NEW.date_administered < v_pat.date_of_birth THEN
        RAISE EXCEPTION 'The vaccination date cannot be before the patient''s date of birth.';
    END IF;
    IF NEW.dose_number > v_vac.max_doses THEN
        RAISE EXCEPTION '% allows at most % dose(s).', v_vac.name, v_vac.max_doses;
    END IF;
    IF EXISTS (SELECT 1 FROM vaccination_record r
               WHERE r.patient_id = NEW.patient_id AND r.vaccine_id = NEW.vaccine_id
                 AND r.dose_number = NEW.dose_number AND r.status = 'valid') THEN
        RAISE EXCEPTION 'Dose % of % has already been recorded for this patient.',
                        NEW.dose_number, v_vac.name;
    END IF;

    -- schedule rules (skipped when switched off in Settings, or overridden with a reason)
    IF NEW.dose_number > 1 AND v_enforce AND NOT v_override THEN
        SELECT r.date_administered INTO v_prev
          FROM vaccination_record r
         WHERE r.patient_id = NEW.patient_id AND r.vaccine_id = NEW.vaccine_id
           AND r.dose_number = NEW.dose_number - 1 AND r.status = 'valid';
        IF v_prev IS NULL THEN
            RAISE EXCEPTION 'Dose % of % cannot be recorded before dose %.',
                            NEW.dose_number, v_vac.name, NEW.dose_number - 1;
        END IF;
        IF NEW.date_administered < v_prev + v_vac.min_interval_days THEN
            RAISE EXCEPTION 'Minimum interval is % days between doses (earliest allowed date: %).',
                            v_vac.min_interval_days, v_prev + v_vac.min_interval_days;
        END IF;
    END IF;

    -- stock: use the chosen batch, or the batch that expires first (FEFO)
    IF NEW.batch_id IS NOT NULL THEN
        SELECT * INTO v_batch FROM stock_batch WHERE batch_id = NEW.batch_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'The selected stock batch does not exist.';
        END IF;
        IF v_batch.vaccine_id <> NEW.vaccine_id THEN
            RAISE EXCEPTION 'Batch % is not a batch of %.', v_batch.batch_number, v_vac.name;
        END IF;
        IF v_batch.facility_id <> NEW.facility_id THEN
            RAISE EXCEPTION 'Batch % belongs to a different facility.', v_batch.batch_number;
        END IF;
        IF v_batch.expiry_date < NEW.date_administered THEN
            RAISE EXCEPTION 'Batch % expired on %.', v_batch.batch_number, v_batch.expiry_date;
        END IF;
        IF v_batch.quantity < 1 THEN
            RAISE EXCEPTION 'Batch % has no doses left.', v_batch.batch_number;
        END IF;
    ELSE
        SELECT * INTO v_batch
          FROM stock_batch b
         WHERE b.facility_id = NEW.facility_id AND b.vaccine_id = NEW.vaccine_id
           AND b.quantity > 0 AND b.expiry_date >= NEW.date_administered
         ORDER BY b.expiry_date, b.batch_id
         LIMIT 1
           FOR UPDATE;
        IF NOT FOUND AND NOT fn_setting_bool('allow_without_stock', FALSE) THEN
            RAISE EXCEPTION 'No usable stock of % at this facility (batches are empty or expired).', v_vac.name;
        END IF;
    END IF;

    IF v_batch.batch_id IS NOT NULL THEN
        NEW.batch_id     := v_batch.batch_id;
        NEW.batch_number := v_batch.batch_number;
        UPDATE stock_batch SET quantity = quantity - 1 WHERE batch_id = v_batch.batch_id;
        INSERT INTO stock_movement (batch_id, change_qty, reason, record_id, user_id)
        VALUES (v_batch.batch_id, -1, 'administered', NEW.record_id, fn_current_user_id());
    END IF;
    RETURN NEW;
END;
$$;

-- 7.3 Records are immutable; the only allowed change is voiding
CREATE FUNCTION trg_record_before_update() RETURNS TRIGGER
LANGUAGE plpgsql AS
$$
BEGIN
    IF NEW.patient_id        IS DISTINCT FROM OLD.patient_id
       OR NEW.vaccine_id     IS DISTINCT FROM OLD.vaccine_id
       OR NEW.worker_id      IS DISTINCT FROM OLD.worker_id
       OR NEW.facility_id    IS DISTINCT FROM OLD.facility_id
       OR NEW.batch_id       IS DISTINCT FROM OLD.batch_id
       OR NEW.dose_number    IS DISTINCT FROM OLD.dose_number
       OR NEW.date_administered IS DISTINCT FROM OLD.date_administered THEN
        RAISE EXCEPTION 'Vaccination records cannot be edited. Void the record and enter a new one.';
    END IF;
    IF OLD.status = 'voided' AND NEW.status <> 'voided' THEN
        RAISE EXCEPTION 'A voided record cannot be restored.';
    END IF;
    IF OLD.status = 'valid' AND NEW.status = 'voided' THEN
        IF COALESCE(BTRIM(NEW.voided_reason), '') = '' THEN
            RAISE EXCEPTION 'A reason is required to void a vaccination record.';
        END IF;
        NEW.voided_at := now();
        NEW.voided_by := fn_current_user_id();
        IF NEW.void_restock AND OLD.batch_id IS NOT NULL THEN
            UPDATE stock_batch SET quantity = quantity + 1 WHERE batch_id = OLD.batch_id;
            INSERT INTO stock_movement (batch_id, change_qty, reason, record_id, user_id)
            VALUES (OLD.batch_id, 1, 'voided_dose', OLD.record_id, fn_current_user_id());
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION trg_record_block_delete() RETURNS TRIGGER
LANGUAGE plpgsql AS
$$
BEGIN
    RAISE EXCEPTION 'Vaccination records cannot be deleted. Void the record instead.';
    RETURN OLD;
END;
$$;

-- 7.4 Generic audit trail: who changed what, with before/after copies
CREATE FUNCTION trg_audit() RETURNS TRIGGER
LANGUAGE plpgsql AS
$$
DECLARE
    v_old  JSONB;
    v_new  JSONB;
    v_row  INT;
    v_user INT := fn_current_user_id();
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_old := to_jsonb(OLD);
    ELSIF TG_OP = 'UPDATE' THEN
        v_old := to_jsonb(OLD);
        v_new := to_jsonb(NEW);
    ELSE
        v_new := to_jsonb(NEW);
    END IF;
    IF TG_NARGS > 0 THEN
        v_row := (COALESCE(v_new, v_old) ->> TG_ARGV[0])::INT;
    END IF;
    INSERT INTO audit_log (table_name, action, row_id, user_id, username, old_data, new_data)
    VALUES (TG_TABLE_NAME, TG_OP, v_row, v_user,
            (SELECT u.username FROM app_user u WHERE u.user_id = v_user), v_old, v_new);
    RETURN NULL;
END;
$$;

-- ---------------------------------------------------------------------
-- 8. Triggers
-- ---------------------------------------------------------------------
CREATE TRIGGER patient_validate
    BEFORE INSERT OR UPDATE ON patient
    FOR EACH ROW EXECUTE FUNCTION trg_patient_validate();

CREATE TRIGGER record_before_insert
    BEFORE INSERT ON vaccination_record
    FOR EACH ROW EXECUTE FUNCTION trg_record_before_insert();

CREATE TRIGGER record_before_update
    BEFORE UPDATE ON vaccination_record
    FOR EACH ROW EXECUTE FUNCTION trg_record_before_update();

CREATE TRIGGER record_block_delete
    BEFORE DELETE ON vaccination_record
    FOR EACH ROW EXECUTE FUNCTION trg_record_block_delete();

CREATE TRIGGER audit_patient   AFTER INSERT OR UPDATE OR DELETE ON patient
    FOR EACH ROW EXECUTE FUNCTION trg_audit('patient_id');
CREATE TRIGGER audit_record    AFTER INSERT OR UPDATE OR DELETE ON vaccination_record
    FOR EACH ROW EXECUTE FUNCTION trg_audit('record_id');
CREATE TRIGGER audit_vaccine   AFTER INSERT OR UPDATE OR DELETE ON vaccine
    FOR EACH ROW EXECUTE FUNCTION trg_audit('vaccine_id');
CREATE TRIGGER audit_facility  AFTER INSERT OR UPDATE OR DELETE ON facility
    FOR EACH ROW EXECUTE FUNCTION trg_audit('facility_id');
CREATE TRIGGER audit_worker    AFTER INSERT OR UPDATE OR DELETE ON health_worker
    FOR EACH ROW EXECUTE FUNCTION trg_audit('worker_id');
CREATE TRIGGER audit_adverse   AFTER INSERT OR UPDATE OR DELETE ON adverse_event
    FOR EACH ROW EXECUTE FUNCTION trg_audit('event_id');
CREATE TRIGGER audit_setting   AFTER INSERT OR UPDATE OR DELETE ON app_setting
    FOR EACH ROW EXECUTE FUNCTION trg_audit();

-- ---------------------------------------------------------------------
-- 9. Views used by the program
-- ---------------------------------------------------------------------
CREATE VIEW v_vaccination_history AS
SELECT r.record_id, r.patient_id,
       p.first_name || ' ' || p.last_name AS patient_name,
       r.vaccine_id, v.name AS vaccine, r.dose_number, v.doses_required,
       r.date_administered, r.batch_number,
       w.full_name AS administered_by, f.name AS facility,
       r.site, r.status, r.notes, r.override_reason, r.voided_reason, r.voided_at,
       (SELECT COUNT(*) FROM adverse_event a WHERE a.record_id = r.record_id)::INT AS adverse_events
FROM vaccination_record r
JOIN patient       p ON p.patient_id  = r.patient_id
JOIN vaccine       v ON v.vaccine_id  = r.vaccine_id
JOIN health_worker w ON w.worker_id   = r.worker_id
JOIN facility      f ON f.facility_id = r.facility_id;

CREATE VIEW v_patient_progress AS
SELECT p.patient_id, p.first_name || ' ' || p.last_name AS patient_name,
       v.vaccine_id, v.name AS vaccine,
       COUNT(r.record_id)::INT AS doses_received, v.doses_required,
       CASE WHEN COUNT(r.record_id) >= v.doses_required THEN 'Complete' ELSE 'In progress' END AS status,
       MAX(r.date_administered) AS last_dose_date
FROM vaccination_record r
JOIN patient p ON p.patient_id = r.patient_id
JOIN vaccine v ON v.vaccine_id = r.vaccine_id
WHERE r.status = 'valid'
GROUP BY p.patient_id, p.first_name, p.last_name, v.vaccine_id, v.name, v.doses_required;

CREATE VIEW v_batch_overview AS
SELECT b.batch_id, b.facility_id, f.name AS facility, b.vaccine_id, v.name AS vaccine,
       b.batch_number, b.expiry_date, b.quantity, b.received_on, b.supplier,
       (b.expiry_date - CURRENT_DATE) AS days_to_expiry,
       CASE WHEN b.quantity = 0 THEN 'EMPTY'
            WHEN b.expiry_date < CURRENT_DATE THEN 'EXPIRED'
            WHEN b.expiry_date <= CURRENT_DATE + fn_setting_int('expiry_warning_days', 30) THEN 'EXPIRING'
            ELSE 'OK' END AS batch_status
FROM stock_batch b
JOIN facility f ON f.facility_id = b.facility_id
JOIN vaccine  v ON v.vaccine_id  = b.vaccine_id;

CREATE VIEW v_stock_levels AS
SELECT s.*,
       CASE WHEN s.usable_quantity = 0 THEN 'OUT'
            WHEN s.usable_quantity < fn_setting_int('low_stock_threshold', 10) THEN 'LOW'
            ELSE 'OK' END AS stock_status
FROM (
    SELECT f.facility_id, f.name AS facility, v.vaccine_id, v.name AS vaccine,
           COALESCE(SUM(b.quantity) FILTER (WHERE b.expiry_date >= CURRENT_DATE), 0)::INT AS usable_quantity,
           COALESCE(SUM(b.quantity) FILTER (WHERE b.expiry_date <  CURRENT_DATE), 0)::INT AS expired_quantity,
           MIN(b.expiry_date) FILTER (WHERE b.quantity > 0 AND b.expiry_date >= CURRENT_DATE) AS next_expiry
    FROM stock_batch b
    JOIN facility f ON f.facility_id = b.facility_id
    JOIN vaccine  v ON v.vaccine_id  = b.vaccine_id
    WHERE f.is_active AND v.is_active
    GROUP BY f.facility_id, f.name, v.vaccine_id, v.name
) s;
"""

PROCEDURES_V2_SQL = r"""
-- =====================================================================
-- ImmunoCore - STORED PROCEDURES, migration 2 (PostgreSQL 11+)
--
-- Applied automatically after migration 1. Run them with CALL, for example:
--   CALL sp_record_vaccination(1, 3, 2, 1, CURRENT_DATE, NULL, NULL, NULL, NULL, NULL::INT);
--
-- Each procedure runs as ONE transaction together with the table triggers:
-- the triggers validate the dose (order, interval, expiry, stock) and reduce
-- the stock, the procedure returns the new id through its INOUT parameter.
-- The program itself calls these procedures for every write operation below.
-- =====================================================================

-- 1) Record a vaccination --------------------------------------------
CREATE PROCEDURE sp_record_vaccination(
    p_patient_id      INT,
    p_vaccine_id      INT,
    p_worker_id       INT,
    p_dose_number     INT,
    p_date            DATE,
    p_batch_id        INT,        -- NULL = earliest-expiry batch is chosen automatically
    p_site            VARCHAR,
    p_notes           VARCHAR,
    p_override_reason VARCHAR,    -- a written reason lets a clinician bypass schedule rules
    INOUT p_record_id INT
)
LANGUAGE plpgsql AS
$$
BEGIN
    INSERT INTO vaccination_record (patient_id, vaccine_id, worker_id, dose_number, date_administered,
                                    batch_id, site, notes, override_reason)
    VALUES (p_patient_id, p_vaccine_id, p_worker_id, p_dose_number, COALESCE(p_date, CURRENT_DATE),
            p_batch_id, NULLIF(BTRIM(p_site), ''), NULLIF(BTRIM(p_notes), ''),
            NULLIF(BTRIM(p_override_reason), ''))
    RETURNING record_id INTO p_record_id;
END;
$$;

-- 2) Void a vaccination (records are never deleted) --------------------
CREATE PROCEDURE sp_void_vaccination(
    p_record_id INT,
    p_reason    VARCHAR,
    p_restock   BOOLEAN           -- TRUE = the dose was never used: return it to stock
)
LANGUAGE plpgsql AS
$$
BEGIN
    IF COALESCE(BTRIM(p_reason), '') = '' THEN
        RAISE EXCEPTION 'A reason is required to void a vaccination record.';
    END IF;
    UPDATE vaccination_record
       SET status = 'voided', voided_reason = BTRIM(p_reason), void_restock = COALESCE(p_restock, FALSE)
     WHERE record_id = p_record_id AND status = 'valid';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'The record was not found or is already voided.';
    END IF;
END;
$$;

-- 3) Report an adverse event following immunization --------------------
CREATE PROCEDURE sp_report_adverse_event(
    p_record_id    INT,
    p_onset        DATE,
    p_severity     VARCHAR,
    p_description  VARCHAR,
    p_outcome      VARCHAR,
    INOUT p_event_id INT
)
LANGUAGE plpgsql AS
$$
BEGIN
    IF COALESCE(BTRIM(p_description), '') = '' THEN
        RAISE EXCEPTION 'Please describe what happened.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM vaccination_record r
                    WHERE r.record_id = p_record_id AND r.status = 'valid') THEN
        RAISE EXCEPTION 'Adverse events can only be reported on valid vaccination records.';
    END IF;
    INSERT INTO adverse_event (record_id, onset_date, severity, description, outcome, reported_by)
    VALUES (p_record_id, p_onset, p_severity, BTRIM(p_description),
            COALESCE(p_outcome, 'Unknown'), fn_current_user_id())
    RETURNING event_id INTO p_event_id;
END;
$$;

-- 4) Receive stock (creates the batch, or adds to an existing one) -----
CREATE PROCEDURE sp_receive_stock(
    p_facility_id  INT,
    p_vaccine_id   INT,
    p_batch_number VARCHAR,
    p_expiry       DATE,
    p_quantity     INT,
    p_supplier     VARCHAR,
    p_note         VARCHAR,
    INOUT p_batch_id INT
)
LANGUAGE plpgsql AS
$$
BEGIN
    IF COALESCE(BTRIM(p_batch_number), '') = '' THEN
        RAISE EXCEPTION 'A batch (lot) number is required.';
    END IF;
    IF p_quantity IS NULL OR p_quantity < 1 THEN
        RAISE EXCEPTION 'The quantity must be at least 1.';
    END IF;
    IF p_expiry IS NULL OR p_expiry <= CURRENT_DATE THEN
        RAISE EXCEPTION 'This batch is already expired - it cannot be received into stock.';
    END IF;

    INSERT INTO stock_batch (facility_id, vaccine_id, batch_number, expiry_date, quantity, supplier)
    VALUES (p_facility_id, p_vaccine_id, BTRIM(p_batch_number), p_expiry, p_quantity,
            NULLIF(BTRIM(p_supplier), ''))
    ON CONFLICT (facility_id, vaccine_id, batch_number)
    DO UPDATE SET quantity = stock_batch.quantity + EXCLUDED.quantity
    RETURNING batch_id INTO p_batch_id;

    INSERT INTO stock_movement (batch_id, change_qty, reason, note, user_id)
    VALUES (p_batch_id, p_quantity, 'received', NULLIF(BTRIM(p_note), ''), fn_current_user_id());
END;
$$;

-- 5) Adjust a batch (stock-take, loss, breakage) ------------------------
CREATE PROCEDURE sp_adjust_stock(
    p_batch_id INT,
    p_delta    INT,               -- negative removes doses
    p_reason   VARCHAR,           -- 'adjustment' or 'discarded'
    p_note     VARCHAR,
    INOUT p_new_quantity INT
)
LANGUAGE plpgsql AS
$$
BEGIN
    IF p_reason IS NULL OR p_reason NOT IN ('adjustment', 'discarded') THEN
        RAISE EXCEPTION 'Unknown adjustment reason.';
    END IF;
    IF p_delta IS NULL OR p_delta = 0 THEN
        RAISE EXCEPTION 'The change cannot be zero.';
    END IF;
    IF COALESCE(BTRIM(p_note), '') = '' THEN
        RAISE EXCEPTION 'Please add a short note explaining the adjustment.';
    END IF;

    UPDATE stock_batch SET quantity = quantity + p_delta
     WHERE batch_id = p_batch_id
    RETURNING quantity INTO p_new_quantity;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Batch not found.';
    END IF;

    INSERT INTO stock_movement (batch_id, change_qty, reason, note, user_id)
    VALUES (p_batch_id, p_delta, p_reason, BTRIM(p_note), fn_current_user_id());
END;
$$;

-- 6) Write off every expired batch (NULL facility = all facilities) ----
CREATE PROCEDURE sp_discard_expired(
    p_facility_id INT,
    INOUT p_doses INT
)
LANGUAGE plpgsql AS
$$
DECLARE
    r RECORD;
BEGIN
    p_doses := 0;
    FOR r IN
        SELECT b.batch_id, b.quantity
          FROM stock_batch b
         WHERE b.expiry_date < CURRENT_DATE AND b.quantity > 0
           AND (p_facility_id IS NULL OR b.facility_id = p_facility_id)
           FOR UPDATE
    LOOP
        UPDATE stock_batch SET quantity = 0 WHERE batch_id = r.batch_id;
        INSERT INTO stock_movement (batch_id, change_qty, reason, note, user_id)
        VALUES (r.batch_id, -r.quantity, 'discarded', 'Expired - written off', fn_current_user_id());
        p_doses := p_doses + r.quantity;
    END LOOP;
END;
$$;
"""

SAMPLE_DATA_SQL = r"""
-- =====================================================================
-- ImmunoCore - illustrative sample data (loaded on first run only)
-- All dates are relative to TODAY so the demo always shows realistic
-- "overdue", "due soon" and "expiring" items.
-- The vaccine schedule below is ILLUSTRATIVE: verify it against your
-- national immunization schedule before real use.
-- =====================================================================

INSERT INTO facility (name, district, address, phone) VALUES
 ('Connaught Hospital',                 'Western Area Urban', 'Percival Street, Freetown',  '+23222222001'),
 ('Princess Christian Maternity Hospital','Western Area Urban','Fourah Bay Road, Freetown', '+23222222002'),
 ('Kissy Health Centre',                'Western Area Urban', 'Kissy Road, Freetown',       '+23222222003'),
 ('Wellington Community Health Centre', 'Western Area Rural', 'Wellington, Freetown',       '+23222222004');

INSERT INTO health_worker (full_name, role, phone, facility_id) VALUES
 ('Aminata Kamara',      'Nurse',      '+23276000001', 1),
 ('Dr. Mohamed Sesay',   'Doctor',     '+23276000002', 2),
 ('Fatmata Bangura',     'Vaccinator', '+23276000003', 3),
 ('Ibrahim Conteh',      'Vaccinator', '+23276000004', 4),
 ('Mariama Jalloh',      'Midwife',    '+23276000005', 2);

INSERT INTO vaccine (name, disease, route, doses_required, max_doses, min_interval_days,
                     recommended_interval_days, first_dose_age_days, max_start_age_days, is_routine, notes) VALUES
 ('BCG',             'Tuberculosis',                                       'Intradermal',   1, 1,  0,   0,   0, 365, TRUE,  'Birth dose'),
 ('OPV',             'Poliomyelitis (oral vaccine)',                       'Oral',          3, 3, 28,  28,  42, 365, TRUE,  'Doses at 6, 10 and 14 weeks'),
 ('Pentavalent',     'Diphtheria, tetanus, pertussis, hepatitis B, Hib',   'Intramuscular', 3, 3, 28,  28,  42, 365, TRUE,  'Doses at 6, 10 and 14 weeks'),
 ('PCV13',           'Pneumococcal disease',                               'Intramuscular', 3, 3, 28,  28,  42, 365, TRUE,  'Doses at 6, 10 and 14 weeks'),
 ('Rotavirus',       'Rotavirus diarrhoea',                                'Oral',          2, 2, 28,  28,  42, 240, TRUE,  'Doses at 6 and 10 weeks'),
 ('IPV',             'Poliomyelitis (injectable)',                         'Intramuscular', 1, 1,  0,   0,  98, 365, TRUE,  'Single dose at 14 weeks'),
 ('Measles-Rubella', 'Measles and rubella',                                'Subcutaneous',  2, 2, 28, 270, 270, 730, TRUE,  'Doses at 9 and 18 months'),
 ('Yellow Fever',    'Yellow fever',                                       'Subcutaneous',  1, 1,  0,   0, 270, 730, TRUE,  'Single dose at 9 months'),
 ('COVID-19',        'COVID-19',                                           'Intramuscular', 2, 4, 21,  28,   0, NULL, FALSE,'Boosters allowed up to 4 doses');

INSERT INTO patient (first_name, last_name, date_of_birth, gender, phone, guardian_name, guardian_phone,
                     district, address, facility_id) VALUES
 ('Aisha',   'Koroma',  CURRENT_DATE - 120,   'F', NULL,           'Hawa Koroma',    '+23276100011', 'Western Area Urban', 'Kissy Road, Freetown',  3),
 ('Mohamed', 'Sesay',   CURRENT_DATE - 300,   'M', NULL,           'Fatmata Sesay',  '+23276100012', 'Western Area Urban', 'Fourah Bay, Freetown',  2),
 ('Fatu',    'Bangura', CURRENT_DATE - 600,   'F', NULL,           'Isata Bangura',  '+23276100013', 'Western Area Rural', 'Wellington, Freetown',  4),
 ('Samuel',  'Kamara',  CURRENT_DATE - 10,    'M', NULL,           'Mabinty Kamara', '+23276100014', 'Western Area Urban', 'Congo Town, Freetown',   2),
 ('Hawa',    'Jalloh',  CURRENT_DATE - 1800,  'F', NULL,           'Musa Jalloh',    '+23276100015', 'Western Area Urban', 'Brookfields, Freetown', 1),
 ('Mariama', 'Barrie',  CURRENT_DATE - 50,    'F', NULL,           'Aminata Barrie', '+23276100016', 'Western Area Rural', 'Waterloo',              4),
 ('Ibrahim', 'Conteh',  CURRENT_DATE - 12000, 'M', '+23277200001', NULL,             NULL,           'Western Area Urban', 'Lumley, Freetown',      1),
 ('Isatu',   'Conteh',  CURRENT_DATE - 11000, 'F', '+23277200002', NULL,             NULL,           'Western Area Urban', 'Lumley, Freetown',      1),
 ('Alhaji',  'Turay',   CURRENT_DATE - 16000, 'M', '+23277200003', NULL,             NULL,           'Western Area Rural', 'Hastings',              4);

-- Opening stock: one batch of every vaccine at every facility
INSERT INTO stock_batch (facility_id, vaccine_id, batch_number, expiry_date, quantity, received_on, supplier)
SELECT f.facility_id, v.vaccine_id,
       upper(left(regexp_replace(v.name, '[^A-Za-z0-9]', '', 'g'), 4)) || '-' || to_char(CURRENT_DATE, 'YY') || '-' || f.facility_id,
       CURRENT_DATE + 300 + (v.vaccine_id * 10), 300, CURRENT_DATE - 30, 'Central Medical Stores'
FROM facility f CROSS JOIN vaccine v;

INSERT INTO stock_movement (batch_id, change_qty, reason, note)
SELECT batch_id, quantity, 'received', 'Opening stock' FROM stock_batch;

DO $seed$
DECLARE
    r    RECORD;
    v_b  INT;
    v_q  INT;
BEGIN
    -- Children: offsets are days after birth. Triggers validate every dose and reduce stock.
    FOR r IN
        SELECT p.patient_id, v.vaccine_id, x.dose, p.date_of_birth + x.plus AS given,
               ((p.patient_id - 1) % 5) + 1 AS worker_id
        FROM (VALUES
            ('Aisha','BCG',1,0),
            ('Aisha','OPV',1,42),('Aisha','OPV',2,70),
            ('Aisha','Pentavalent',1,42),('Aisha','Pentavalent',2,70),
            ('Aisha','PCV13',1,42),('Aisha','PCV13',2,70),
            ('Aisha','Rotavirus',1,42),('Aisha','Rotavirus',2,70),

            ('Mohamed','BCG',1,0),
            ('Mohamed','OPV',1,42),('Mohamed','OPV',2,70),('Mohamed','OPV',3,98),
            ('Mohamed','Pentavalent',1,42),('Mohamed','Pentavalent',2,70),('Mohamed','Pentavalent',3,98),
            ('Mohamed','PCV13',1,42),('Mohamed','PCV13',2,70),('Mohamed','PCV13',3,98),
            ('Mohamed','Rotavirus',1,42),('Mohamed','Rotavirus',2,70),
            ('Mohamed','IPV',1,98),

            ('Fatu','BCG',1,0),
            ('Fatu','OPV',1,42),('Fatu','OPV',2,70),('Fatu','OPV',3,98),
            ('Fatu','Pentavalent',1,42),('Fatu','Pentavalent',2,70),('Fatu','Pentavalent',3,98),
            ('Fatu','PCV13',1,42),('Fatu','PCV13',2,70),('Fatu','PCV13',3,98),
            ('Fatu','Rotavirus',1,42),('Fatu','Rotavirus',2,70),
            ('Fatu','IPV',1,98),
            ('Fatu','Measles-Rubella',1,280),('Fatu','Yellow Fever',1,280),

            ('Samuel','BCG',1,2),

            ('Hawa','BCG',1,1),
            ('Hawa','OPV',1,42),('Hawa','OPV',2,70),('Hawa','OPV',3,98),
            ('Hawa','Pentavalent',1,42),('Hawa','Pentavalent',2,70),('Hawa','Pentavalent',3,98),
            ('Hawa','PCV13',1,42),('Hawa','PCV13',2,70),('Hawa','PCV13',3,98),
            ('Hawa','Rotavirus',1,42),('Hawa','Rotavirus',2,70),
            ('Hawa','IPV',1,98),
            ('Hawa','Measles-Rubella',1,280),('Hawa','Measles-Rubella',2,560),
            ('Hawa','Yellow Fever',1,280)
        ) AS x(fn, vn, dose, plus)
        JOIN patient p ON p.first_name = x.fn
        JOIN vaccine v ON v.name = x.vn
        ORDER BY p.patient_id, v.vaccine_id, x.dose
    LOOP
        INSERT INTO vaccination_record (patient_id, vaccine_id, worker_id, dose_number, date_administered)
        VALUES (r.patient_id, r.vaccine_id, r.worker_id, r.dose, r.given);
    END LOOP;

    -- Adults: offsets are days before today
    FOR r IN
        SELECT p.patient_id, v.vaccine_id, x.dose, CURRENT_DATE - x.ago AS given,
               ((p.patient_id - 1) % 5) + 1 AS worker_id
        FROM (VALUES
            ('Ibrahim','COVID-19',1,400),('Ibrahim','COVID-19',2,372),
            ('Isatu','COVID-19',1,200),
            ('Alhaji','Yellow Fever',1,3000)
        ) AS x(fn, vn, dose, ago)
        JOIN patient p ON p.first_name = x.fn
        JOIN vaccine v ON v.name = x.vn
        ORDER BY p.patient_id, v.vaccine_id, x.dose
    LOOP
        INSERT INTO vaccination_record (patient_id, vaccine_id, worker_id, dose_number, date_administered)
        VALUES (r.patient_id, r.vaccine_id, r.worker_id, r.dose, r.given);
    END LOOP;

    -- Show the stock alerts: low stock, a batch about to expire, an expired batch
    SELECT b.batch_id, b.quantity INTO v_b, v_q
      FROM stock_batch b JOIN vaccine v ON v.vaccine_id = b.vaccine_id
     WHERE b.facility_id = 3 AND v.name = 'Yellow Fever';
    UPDATE stock_batch SET quantity = 5 WHERE batch_id = v_b;
    INSERT INTO stock_movement (batch_id, change_qty, reason, note)
    VALUES (v_b, 5 - v_q, 'adjustment', 'Issued to outreach teams');

    INSERT INTO stock_batch (facility_id, vaccine_id, batch_number, expiry_date, quantity, supplier)
    SELECT 1, vaccine_id, 'BCG-NEAR-EXP', CURRENT_DATE + 20, 40, 'Central Medical Stores'
      FROM vaccine WHERE name = 'BCG';
    INSERT INTO stock_batch (facility_id, vaccine_id, batch_number, expiry_date, quantity, supplier)
    SELECT 2, vaccine_id, 'OPV-OLD-LOT', CURRENT_DATE - 5, 12, 'Central Medical Stores'
      FROM vaccine WHERE name = 'OPV';
    INSERT INTO stock_movement (batch_id, change_qty, reason, note)
    SELECT batch_id, quantity, 'received', 'Opening stock'
      FROM stock_batch WHERE batch_number IN ('BCG-NEAR-EXP', 'OPV-OLD-LOT');

    -- One sample adverse event following immunization
    INSERT INTO adverse_event (record_id, onset_date, severity, description, outcome)
    SELECT r2.record_id, r2.date_administered + 1, 'Mild',
           'Low-grade fever and irritability for one day', 'Recovered'
      FROM vaccination_record r2
      JOIN patient p ON p.patient_id = r2.patient_id
      JOIN vaccine v ON v.vaccine_id = r2.vaccine_id
     WHERE p.first_name = 'Aisha' AND v.name = 'Pentavalent' AND r2.dose_number = 2;
END
$seed$;
"""

# (version, description, script).  Add new tuples here for future upgrades;
# existing installations are upgraded automatically, in order, on start-up.
MIGRATIONS = [
    (1, "Base schema", SCHEMA_V1_SQL),
    (2, "Stored procedures", PROCEDURES_V2_SQL),
]


# =====================================================================
# 2. CONFIGURATION, PREFERENCES, LOGGING
# =====================================================================
def data_dir() -> Path:
    """Folder for the log file and saved (non-secret) preferences."""
    path = Path(os.getenv("IMMUNO_HOME") or Path.home() / ".immunocore")
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        path = Path.cwd()
    return path


def setup_logging(level: int = logging.INFO) -> None:
    if log.handlers:
        return
    log.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    try:
        file_handler = RotatingFileHandler(data_dir() / "immunocore.log",
                                           maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(fmt)
        log.addHandler(file_handler)
    except OSError:
        pass
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    console.setLevel(logging.WARNING)
    log.addHandler(console)


class Preferences:
    """Small JSON file with non-secret user preferences (theme, last server...)."""

    def __init__(self, path: Path | None = None):
        self.path = path or data_dir() / "preferences.json"
        self._data: dict = {}
        try:
            self._data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value) -> None:
        self._data[key] = value
        try:
            self.path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
        except OSError:
            log.warning("Could not save preferences to %s", self.path)


@dataclass(frozen=True)
class DbConfig:
    host: str = "localhost"
    port: int = 5432
    dbname: str = "immunocore"
    user: str = "postgres"
    password: str = ""
    seed_sample: bool = True

    @classmethod
    def from_env(cls, prefs: Preferences | None = None) -> "DbConfig":
        """Environment variables win, then saved preferences, then defaults.
        The password is NEVER saved to disk."""
        prefs = prefs or Preferences()

        def pick(env: str, pref: str, default):
            return os.getenv(env) or prefs.get(pref, default)

        try:
            port = int(pick("IMMUNO_DB_PORT", "db_port", 5432))
        except (TypeError, ValueError):
            port = 5432
        seed = os.getenv("IMMUNO_SEED_SAMPLE", "1").strip().lower() not in ("0", "false", "no", "off")
        return cls(host=pick("IMMUNO_DB_HOST", "db_host", "localhost"), port=port,
                   dbname=pick("IMMUNO_DB_NAME", "db_name", "immunocore"),
                   user=pick("IMMUNO_DB_USER", "db_user", "postgres"),
                   password=os.getenv("IMMUNO_DB_PASSWORD", ""), seed_sample=seed)

    def connect_args(self, dbname: str | None = None) -> dict:
        return {"host": self.host, "port": self.port, "user": self.user,
                "password": self.password, "dbname": dbname or self.dbname,
                "connect_timeout": 5, "application_name": APP_NAME}

    def remember(self, prefs: Preferences) -> None:
        prefs.set("db_host", self.host)
        prefs.set("db_port", self.port)
        prefs.set("db_name", self.dbname)
        prefs.set("db_user", self.user)


# =====================================================================
# 3. ERRORS AND SECURITY
# =====================================================================
class ImmunoError(Exception):
    """Base class: the message is always safe to show to the user."""


class DatabaseError(ImmunoError):
    def __init__(self, message: str, connection_lost: bool = False):
        super().__init__(message)
        self.connection_lost = connection_lost


class AuthError(ImmunoError):
    pass


class PermissionDenied(ImmunoError):
    pass


ROLES = ("Admin", "Clinician", "Vaccinator", "Clerk", "Viewer")

_VIEW = {"patients.view", "vax.view", "stock.view", "reports.view"}
PERMISSIONS: dict[str, set[str]] = {
    "Admin": {"*"},
    "Clinician": _VIEW | {"patients.edit", "patients.archive", "vax.record", "vax.void",
                          "vax.override", "adverse.report", "stock.manage", "reports.export",
                          "import.patients", "certificate.issue"},
    "Vaccinator": _VIEW | {"patients.edit", "vax.record", "adverse.report",
                           "certificate.issue", "reports.export"},
    "Clerk": _VIEW | {"patients.edit", "patients.archive", "import.patients",
                      "certificate.issue", "reports.export"},
    "Viewer": set(_VIEW),
}
ROLE_DESCRIPTIONS = {
    "Admin": "Everything, including users, catalogue and settings",
    "Clinician": "Patients, vaccinations (incl. void and schedule override), stock, reports",
    "Vaccinator": "Register patients, record vaccinations, report adverse events",
    "Clerk": "Register and archive patients, import data, print certificates",
    "Viewer": "Read-only access",
}


def validate_password_strength(password: str) -> str | None:
    """Returns an error message, or None when the password is acceptable."""
    if len(password) < 8:
        return "The password must have at least 8 characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[0-9]", password):
        return "The password must contain at least one letter and one number."
    return None


def hash_password(password: str) -> str:
    """Salted, slow hash (scrypt; PBKDF2 where scrypt is unavailable)."""
    salt = secrets.token_bytes(16)
    pw = password.encode("utf-8")
    if hasattr(hashlib, "scrypt"):
        try:
            digest = hashlib.scrypt(pw, salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
            return f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"
        except (ValueError, MemoryError):
            pass
    iterations = 390_000
    digest = hashlib.pbkdf2_hmac("sha256", pw, salt, iterations)
    return f"pbkdf2${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        parts = stored.split("$")
        pw = password.encode("utf-8")
        if parts[0] == "scrypt":
            _, n, r, p, salt, digest = parts
            candidate = hashlib.scrypt(pw, salt=bytes.fromhex(salt), n=int(n), r=int(r),
                                       p=int(p), dklen=len(digest) // 2)
        elif parts[0] == "pbkdf2":
            _, iterations, salt, digest = parts
            candidate = hashlib.pbkdf2_hmac("sha256", pw, bytes.fromhex(salt), int(iterations))
        else:
            return False
        return hmac.compare_digest(candidate.hex(), digest)
    except (ValueError, TypeError, AttributeError):
        return False


# =====================================================================
# 4. DATABASE LAYER
# =====================================================================
def friendly_message(exc: Exception) -> str:
    """Turn a raw PostgreSQL error into a sentence a clinic worker can understand."""
    diag = getattr(exc, "diag", None)
    primary = (getattr(diag, "message_primary", None) or "").strip()
    code = getattr(exc, "pgcode", None)
    table = getattr(diag, "table_name", None) or ""
    cname = (getattr(diag, "constraint_name", None) or "").lower()

    if code == "23505":                                           # unique violation
        if "national_id" in cname:
            return "Another patient already has this national ID."
        if "username" in cname:
            return "That username is already taken."
        if table == "vaccination_record" or "dose_once" in cname:
            return "That dose has already been recorded for this patient."
        if table == "stock_batch" or "batch" in cname:
            return "That batch number already exists for this vaccine at this facility."
        return "This record already exists (duplicate value)."
    if code == "23503":                                           # foreign key
        if "update or delete" in primary:
            return ("This item is still used by other records, so it cannot be deleted. "
                    "Archive or deactivate it instead.")
        return "A selected item (patient, vaccine, facility or worker) no longer exists."
    if code == "23514":                                           # check violation
        if "quantity" in cname:
            return "The quantity cannot go below zero."
        return "A value is outside the allowed range."
    if code == "23502":
        return "A required field is empty."
    if code in ("22P02", "22007", "22008", "22003"):
        return "A value has the wrong format."
    if code == "22001":
        return "A text value is too long."
    return primary or str(exc).strip()


class DatabaseManager:
    """Owns the PostgreSQL connection, migrations and every transaction."""

    def __init__(self, config: DbConfig | None = None):
        self.config = config or DbConfig.from_env()
        self._conn = None
        self.user_id: int | None = None       # who is logged in (recorded in the audit trail)

    # ------------------------------------------------------------ connection
    def _driver(self):
        if psycopg2 is None:
            raise DatabaseError("The PostgreSQL driver is missing. Install it with:\n"
                                "    pip install psycopg2-binary")
        return psycopg2

    def connect(self):
        driver = self._driver()
        if self._conn is None or self._conn.closed:
            try:
                self._conn = driver.connect(**self.config.connect_args())
            except driver.Error as exc:
                raise DatabaseError(f"Cannot connect to PostgreSQL: {exc}".strip()) from exc
        return self._conn

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            self._conn.close()
        self._conn = None

    def ensure_database(self) -> bool:
        """Create the database if it does not exist yet. Returns True if created."""
        driver = self._driver()
        try:
            self._conn = driver.connect(**self.config.connect_args())
            return False
        except driver.OperationalError as first_error:
            admin = None
            try:
                admin = driver.connect(**self.config.connect_args(MAINTENANCE_DB))
                admin.autocommit = True               # CREATE DATABASE cannot run in a transaction
                with admin.cursor() as cur:
                    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (self.config.dbname,))
                    if cur.fetchone():
                        raise DatabaseError(f"Cannot open database '{self.config.dbname}': {first_error}".strip())
                    cur.execute(pgsql.SQL("CREATE DATABASE {}").format(pgsql.Identifier(self.config.dbname)))
                log.info("Created database %s", self.config.dbname)
            except driver.OperationalError:
                raise DatabaseError(f"Cannot connect to PostgreSQL: {first_error}".strip()) from first_error
            except driver.Error as exc:
                raise DatabaseError(
                    f"Could not create database '{self.config.dbname}': {friendly_message(exc)}\n"
                    "The PostgreSQL user needs the CREATEDB privilege "
                    "(the default 'postgres' user has it).") from exc
            finally:
                if admin is not None:
                    admin.close()
        return True

    def migrate(self) -> tuple[str, int]:
        """Bring the schema up to date. Each upgrade is one all-or-nothing transaction.

        Returns (status, version) where status is 'installed', 'upgraded' or 'existing'.
        """
        driver = self._driver()
        conn = self.connect()
        latest = max(m[0] for m in MIGRATIONS)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.schema_version') IS NOT NULL")
                has_version_table = cur.fetchone()[0]
                if has_version_table:
                    cur.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version")
                    current = cur.fetchone()[0]
                else:
                    cur.execute("SELECT to_regclass('public.patient') IS NOT NULL")
                    if cur.fetchone()[0]:
                        conn.rollback()
                        raise DatabaseError(
                            f"The database '{self.config.dbname}' already contains tables that were not "
                            f"created by {APP_NAME}.\nChoose a different database name, or drop the old "
                            "tables in pgAdmin and start again.")
                    cur.execute("CREATE TABLE schema_version (version INT PRIMARY KEY, "
                                "name TEXT NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
                    current = 0
            conn.commit()
        except driver.Error as exc:
            conn.rollback()
            raise DatabaseError(f"Could not inspect the database: {friendly_message(exc)}") from exc

        if current > latest:
            raise DatabaseError(f"This database was created by a newer version of {APP_NAME} "
                                f"(schema {current}, this program knows {latest}). Please update the program.")
        applied = []
        for version, name, script in MIGRATIONS:
            if version <= current:
                continue
            try:
                with conn.cursor() as cur:
                    cur.execute(script)               # no parameters: '%' inside the SQL is safe
                    if version == 1 and self.config.seed_sample:
                        cur.execute(SAMPLE_DATA_SQL)
                    cur.execute("INSERT INTO schema_version (version, name) VALUES (%s, %s)", (version, name))
                conn.commit()
            except driver.Error as exc:
                conn.rollback()
                raise DatabaseError(f"Could not apply database step {version} ({name}): "
                                    f"{friendly_message(exc)}") from exc
            applied.append(version)
            log.info("Applied migration %s (%s)", version, name)
        status = "existing" if not applied else ("installed" if current == 0 else "upgraded")
        return status, max(current, *applied) if applied else current

    # ---------------------------------------------------------- transactions
    @contextmanager
    def transaction(self):
        """BEGIN ... COMMIT, or ROLLBACK on any error. Records who is logged in."""
        driver = self._driver()
        conn = self.connect()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if self.user_id is not None:
                    cur.execute("SELECT set_config('app.user_id', %s, true)", (str(self.user_id),))
                yield cur
            conn.commit()
        except driver.Error as exc:
            lost = bool(conn.closed) or isinstance(exc, (driver.InterfaceError, driver.OperationalError))
            try:
                conn.rollback()
            except driver.Error:
                pass
            raise DatabaseError(friendly_message(exc), connection_lost=lost) from exc
        except Exception:
            try:
                conn.rollback()
            except driver.Error:
                pass
            raise

    def _retrying(self, work):
        """Run work() once; if the connection dropped, reconnect and retry once."""
        try:
            return work()
        except DatabaseError as exc:
            if not exc.connection_lost:
                raise
            log.warning("Connection lost - reconnecting")
            self.close()
            return work()

    def fetch_all(self, sql: str, params=None) -> list[dict]:
        def work():
            with self.transaction() as cur:
                cur.execute(sql, params)
                return [dict(r) for r in cur.fetchall()]
        return self._retrying(work)

    def fetch_one(self, sql: str, params=None) -> dict | None:
        rows = self.fetch_all(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params=None):
        row = self.fetch_one(sql, params)
        return next(iter(row.values())) if row else None

    def execute(self, sql: str, params=None, returning: bool = False):
        def work():
            with self.transaction() as cur:
                cur.execute(sql, params)
                if returning:
                    row = cur.fetchone()
                    return dict(row) if row else None
                return None
        return self._retrying(work)

    def audit(self, table: str, action: str, row_id: int | None = None, data: dict | None = None) -> None:
        """Program-level audit entries (login, logout, exports...)."""
        self.execute(
            """INSERT INTO audit_log (table_name, action, row_id, user_id, username, new_data)
               VALUES (%s, %s, %s, %s, (SELECT username FROM app_user WHERE user_id = %s), %s)""",
            (table, action, row_id, self.user_id, self.user_id,
             json.dumps(data, default=str) if data else None))


# =====================================================================
# 5. DOMAIN MODELS  (object-oriented design)
#
# * Abstraction ........ Person is an abstract base class (ABC)
# * Encapsulation ...... private attributes (__phone, __date_of_birth, ...) with
#                        @property getters/setters that validate every change
# * Inheritance ........ single:       Patient -> ChildPatient
#                        hierarchical: Person -> Patient / HealthWorker / UserAccount
#                        multiple:     Patient(Person, PrintableMixin)
# * Polymorphism ....... describe() and get_role() behave differently per class
# * Class / static ..... Patient.build (factory), Person.is_valid_phone (static)
# =====================================================================
class PrintableMixin:
    """Adds a one-line printable format to any class that has describe()."""

    def printable(self) -> str:
        return f"[{self.get_role()}] {self.describe()}"


class Person(ABC):
    """Abstract parent of everybody in the system."""

    _people_created = 0                       # class attribute shared by all instances

    def __init__(self, first_name: str, last_name: str, phone: str | None = None):
        self.first_name = first_name          # goes through the validating setters
        self.last_name = last_name
        self.__phone = None
        self.phone = phone
        Person._people_created += 1

    @property
    def first_name(self) -> str:
        return self.__first_name

    @first_name.setter
    def first_name(self, value: str) -> None:
        self.__first_name = self._clean_name(value, "First name")

    @property
    def last_name(self) -> str:
        return self.__last_name

    @last_name.setter
    def last_name(self, value: str) -> None:
        self.__last_name = self._clean_name(value, "Last name")

    @property
    def phone(self) -> str | None:
        return self.__phone

    @phone.setter
    def phone(self, value: str | None) -> None:
        value = (value or "").strip()
        if value and not Person.is_valid_phone(value):
            raise ValueError("Phone numbers need 7-15 digits (spaces, - ( ) and a leading + are fine).")
        self.__phone = value or None

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @staticmethod
    def _clean_name(value: str, label: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError(f"{label} is required.")
        if len(value) > 60:
            raise ValueError(f"{label} is too long (60 characters maximum).")
        return value

    @staticmethod
    def is_valid_phone(phone: str) -> bool:
        digits = re.sub(r"\D", "", phone)
        return re.fullmatch(r"\+?[0-9 ()\-]+", phone) is not None and 7 <= len(digits) <= 15

    @classmethod
    def people_created(cls) -> int:
        return Person._people_created

    @abstractmethod
    def describe(self) -> str:
        """Human-readable description."""

    @abstractmethod
    def get_role(self) -> str:
        """Role of this person in the system."""


GENDER_LABELS = {"M": "Male", "F": "Female", "O": "Other / unspecified"}


class Patient(Person, PrintableMixin):
    GENDERS = tuple(GENDER_LABELS)            # ('M', 'F', 'O')
    GUARDIAN_AGE = 18                         # class-level rule, updated from the Settings table

    def __init__(self, first_name, last_name, date_of_birth: date, gender: str, phone=None,
                 guardian_name=None, district=None, address=None, patient_id: int | None = None,
                 email=None, national_id=None, guardian_phone=None, notes=None,
                 facility_id: int | None = None, is_archived: bool = False):
        super().__init__(first_name, last_name, phone)
        self.__date_of_birth = None
        self.date_of_birth = date_of_birth
        self.__gender = None
        self.gender = gender
        self.__guardian_name = None
        self.set_guardian_name(guardian_name)
        self.district = (district or "").strip() or None
        self.address = (address or "").strip() or None
        self.patient_id = patient_id
        self.email = (email or "").strip() or None
        if self.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", self.email):
            raise ValueError("The e-mail address does not look valid.")
        self.national_id = (national_id or "").strip() or None
        self.guardian_phone = (guardian_phone or "").strip() or None
        if self.guardian_phone and not Person.is_valid_phone(self.guardian_phone):
            raise ValueError("The guardian's phone number does not look valid.")
        self.notes = (notes or "").strip() or None
        self.facility_id = facility_id
        self.is_archived = bool(is_archived)

    @property
    def date_of_birth(self) -> date:
        return self.__date_of_birth

    @date_of_birth.setter
    def date_of_birth(self, value: date) -> None:
        if not isinstance(value, date):
            raise ValueError("Date of birth must be a valid date.")
        if value > date.today():
            raise ValueError("Date of birth cannot be in the future.")
        if value.year < 1900:
            raise ValueError("Date of birth is not plausible (before 1900).")
        self.__date_of_birth = value

    @property
    def gender(self) -> str:
        return self.__gender

    @gender.setter
    def gender(self, value: str) -> None:
        if value not in Patient.GENDERS:
            raise ValueError("Gender must be Male, Female or Other.")
        self.__gender = value

    def get_guardian_name(self) -> str | None:
        return self.__guardian_name

    def set_guardian_name(self, value: str | None) -> None:
        self.__guardian_name = (value or "").strip() or None

    @staticmethod
    def years_between(dob: date, today: date) -> int:
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    @property
    def age_years(self) -> int:
        return Patient.years_between(self.__date_of_birth, date.today())

    @staticmethod
    def age_label(dob: date, today: date | None = None) -> str:
        """'12 days', '7 months' or '34 years' - infants need finer units than years."""
        today = today or date.today()
        days = (today - dob).days
        if days < 30:
            return f"{days} day{'s' if days != 1 else ''}"
        months = (today.year - dob.year) * 12 + today.month - dob.month - (today.day < dob.day)
        if months < 24:
            return f"{months} month{'s' if months != 1 else ''}"
        years = Patient.years_between(dob, today)
        return f"{years} years"

    @property
    def age_text(self) -> str:
        return Patient.age_label(self.__date_of_birth)

    def describe(self) -> str:
        return f"{self.full_name}, {self.age_text}, {GENDER_LABELS[self.gender]}"

    def get_role(self) -> str:
        return "Patient"

    @classmethod
    def build(cls, **data) -> "Patient":
        """Factory: a ChildPatient when a guardian is required by age, otherwise a Patient."""
        age = cls.years_between(data["date_of_birth"], date.today())
        needs_guardian = cls.GUARDIAN_AGE > 0 and age < cls.GUARDIAN_AGE
        return (ChildPatient if needs_guardian else Patient)(**data)

    @classmethod
    def from_row(cls, row: dict) -> "Patient":
        """Create an object from a database row. Rows that pre-date a stricter guardian
        rule must still load, so they fall back to a plain Patient."""
        keys = ("patient_id", "first_name", "last_name", "date_of_birth", "gender", "phone",
                "guardian_name", "district", "address", "email", "national_id",
                "guardian_phone", "notes", "facility_id", "is_archived")
        data = {k: row.get(k) for k in keys}
        try:
            return cls.build(**data)
        except ValueError:
            return Patient(**data)

    def to_dict(self) -> dict:
        return {
            "patient_id": self.patient_id, "first_name": self.first_name,
            "last_name": self.last_name, "date_of_birth": self.date_of_birth,
            "gender": self.gender, "phone": self.phone, "email": self.email,
            "national_id": self.national_id, "guardian_name": self.get_guardian_name(),
            "guardian_phone": self.guardian_phone, "district": self.district,
            "address": self.address, "notes": self.notes, "facility_id": self.facility_id,
        }


class ChildPatient(Patient):
    """Single inheritance + super() + overriding: a patient who must have a guardian."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.get_guardian_name():
            raise ValueError(f"A guardian name is required for patients under {Patient.GUARDIAN_AGE} years old.")

    def describe(self) -> str:
        return f"{super().describe()} (guardian: {self.get_guardian_name()})"

    def get_role(self) -> str:
        return "Child patient"


class HealthWorker(Person, PrintableMixin):
    """Hierarchical inheritance: a second child of Person. Roles are free text."""
    SUGGESTED_ROLES = ("Nurse", "Doctor", "Vaccinator", "Midwife",
                       "Community Health Officer", "Pharmacist", "Other")

    def __init__(self, first_name, last_name, role, facility_id, phone=None, worker_id=None,
                 license_number=None, is_active=True):
        super().__init__(first_name, last_name, phone)
        role = (role or "").strip()
        if not role:
            raise ValueError("A role is required (for example Nurse or Vaccinator).")
        self.role = role
        self.facility_id = facility_id
        self.worker_id = worker_id
        self.license_number = (license_number or "").strip() or None
        self.is_active = is_active

    def describe(self) -> str:
        return f"{self.full_name} ({self.role})"

    def get_role(self) -> str:
        return "Health worker"

    @classmethod
    def from_row(cls, row: dict) -> "HealthWorker":
        first, _, last = row["full_name"].strip().partition(" ")
        return cls(first, last or "-", row["role"], row["facility_id"], row.get("phone"),
                   row["worker_id"], row.get("license_number"), row.get("is_active", True))


class UserAccount(Person, PrintableMixin):
    """A person who can log in. Third child of Person."""

    def __init__(self, first_name, last_name, username, role, user_id=None, facility_id=None,
                 is_active=True, must_change_password=False):
        super().__init__(first_name, last_name, None)
        if role not in ROLES:
            raise ValueError(f"Role must be one of: {', '.join(ROLES)}.")
        self.username, self.role, self.user_id = username, role, user_id
        self.facility_id, self.is_active = facility_id, is_active
        self.must_change_password = must_change_password

    def can(self, permission: str) -> bool:
        granted = PERMISSIONS.get(self.role, set())
        return "*" in granted or permission in granted

    def describe(self) -> str:
        return f"{self.full_name} ({self.username}, {self.role})"

    def get_role(self) -> str:
        return "User"

    @classmethod
    def from_row(cls, row: dict) -> "UserAccount":
        first, _, last = row["full_name"].strip().partition(" ")
        return cls(first, last or "-", row["username"], row["role"], row["user_id"],
                   row.get("facility_id"), row.get("is_active", True),
                   row.get("must_change_password", False))


class Facility:
    def __init__(self, name: str, district: str, address: str | None = None,
                 facility_id: int | None = None, phone: str | None = None, is_active: bool = True):
        self.facility_id, self.name, self.district = facility_id, name, district
        self.address, self.phone, self.is_active = address, phone, is_active

    def __str__(self) -> str:
        return f"{self.name} ({self.district})"


class Vaccine:
    def __init__(self, name: str, doses_required: int, min_interval_days: int = 0,
                 manufacturer: str | None = None, vaccine_id: int | None = None, *,
                 disease: str | None = None, max_doses: int | None = None,
                 recommended_interval_days: int | None = None, first_dose_age_days: int = 0,
                 max_start_age_days: int | None = None, is_routine: bool = False,
                 route: str | None = None, is_active: bool = True):
        if doses_required < 1:
            raise ValueError("A vaccine needs at least one dose.")
        self.vaccine_id, self.name = vaccine_id, name
        self.doses_required = doses_required
        self.max_doses = max(max_doses or doses_required, doses_required)
        self.min_interval_days = min_interval_days
        self.recommended_interval_days = (min_interval_days if recommended_interval_days is None
                                          else recommended_interval_days)
        self.first_dose_age_days, self.max_start_age_days = first_dose_age_days, max_start_age_days
        self.manufacturer, self.disease, self.route = manufacturer, disease, route
        self.is_routine, self.is_active = is_routine, is_active

    @classmethod
    def from_row(cls, r: dict) -> "Vaccine":
        return cls(r["name"], r["doses_required"], r["min_interval_days"], r.get("manufacturer"),
                   r["vaccine_id"], disease=r.get("disease"), max_doses=r.get("max_doses"),
                   recommended_interval_days=r.get("recommended_interval_days"),
                   first_dose_age_days=r.get("first_dose_age_days") or 0,
                   max_start_age_days=r.get("max_start_age_days"),
                   is_routine=r.get("is_routine", False), route=r.get("route"),
                   is_active=r.get("is_active", True))

    def next_dose_due(self, last_dose: date) -> date:
        """Recommended date of the next dose."""
        return last_dose + timedelta(days=self.recommended_interval_days)

    def earliest_next_dose(self, last_dose: date) -> date:
        """Earliest date the schedule rule allows."""
        return last_dose + timedelta(days=self.min_interval_days)

    @staticmethod
    def is_valid_dose(dose_number: int, max_doses: int) -> bool:
        return 1 <= dose_number <= max_doses

    def __str__(self) -> str:
        return f"{self.name} ({self.doses_required} dose(s))"


class StockBatch:
    def __init__(self, facility_id, vaccine_id, batch_number, expiry_date: date, quantity: int,
                 batch_id=None):
        if quantity < 0:
            raise ValueError("Quantity cannot be negative.")
        self.batch_id, self.facility_id, self.vaccine_id = batch_id, facility_id, vaccine_id
        self.batch_number, self.expiry_date, self.quantity = batch_number, expiry_date, quantity

    def is_expired(self, on: date | None = None) -> bool:
        return self.expiry_date < (on or date.today())

    def days_to_expiry(self, on: date | None = None) -> int:
        return (self.expiry_date - (on or date.today())).days


class VaccinationRecord:
    def __init__(self, patient: Patient, vaccine: Vaccine, worker: HealthWorker,
                 dose_number: int, batch_number: str | None = None,
                 date_administered: date | None = None, record_id: int | None = None):
        if not Vaccine.is_valid_dose(dose_number, vaccine.max_doses):
            raise ValueError(f"{vaccine.name} allows at most {vaccine.max_doses} dose(s).")
        self.record_id = record_id
        self.patient, self.vaccine, self.worker = patient, vaccine, worker
        self.dose_number, self.batch_number = dose_number, batch_number
        self.date_administered = date_administered or date.today()

    def __str__(self) -> str:
        return (f"{self.patient.full_name} received {self.vaccine.name} dose {self.dose_number}/"
                f"{self.vaccine.doses_required} on {self.date_administered} from {self.worker.full_name}")


# =====================================================================
# 6. BUSINESS LOGIC WITHOUT A DATABASE  (pure functions, easy to test)
# =====================================================================
def compute_due_list(patients: list[dict], vaccines: list[dict], progress: dict,
                     today: date | None = None, soon_days: int = 14,
                     include_upcoming: bool = False) -> list[dict]:
    """Who needs which routine dose, and by when?

    progress maps (patient_id, vaccine_id) -> (valid_doses, last_dose_date).
    Dose 1 is due at date_of_birth + first_dose_age_days; later doses at
    last dose + recommended_interval_days.  Patients who never started a series
    and are older than max_start_age_days are no longer eligible and are skipped.
    """
    today = today or date.today()
    result = []
    for p in patients:
        dob = p["date_of_birth"]
        age_days = (today - dob).days
        for v in vaccines:
            if not v.get("is_routine"):
                continue
            doses, last = progress.get((p["patient_id"], v["vaccine_id"]), (0, None))
            if doses >= v["doses_required"]:
                continue
            if doses == 0 or last is None:
                limit = v.get("max_start_age_days")
                if limit is not None and age_days > limit:
                    continue
                due = dob + timedelta(days=v.get("first_dose_age_days") or 0)
                doses = 0
            else:
                due = last + timedelta(days=v.get("recommended_interval_days") or 0)
            delta = (due - today).days
            if delta < 0:
                status = "Overdue"
            elif delta <= soon_days:
                status = "Due soon"
            elif include_upcoming:
                status = "Upcoming"
            else:
                continue
            result.append({
                "patient_id": p["patient_id"],
                "patient_name": f"{p['first_name']} {p['last_name']}",
                "age": Patient.age_label(dob, today),
                "district": p.get("district"),
                "contact": p.get("guardian_phone") or p.get("phone"),
                "guardian_name": p.get("guardian_name"),
                "vaccine_id": v["vaccine_id"], "vaccine": v["name"],
                "next_dose": doses + 1, "doses_required": v["doses_required"],
                "due_date": due, "days_overdue": max(-delta, 0),
                "days_until_due": max(delta, 0), "status": status,
            })
    order = {"Overdue": 0, "Due soon": 1, "Upcoming": 2}
    result.sort(key=lambda r: (order[r["status"]], -r["days_overdue"], r["due_date"], r["patient_name"]))
    return result


def compute_coverage(patients: list[dict], vaccines: list[dict], progress: dict,
                     today: date | None = None) -> list[dict]:
    """Coverage per vaccine = completed / eligible.

    Eligible = patients old enough for dose 1 (and not past the start-age limit),
    plus anybody who already received a dose."""
    today = today or date.today()
    rows = []
    for v in vaccines:
        eligible = completed = in_progress = 0
        for p in patients:
            age_days = (today - p["date_of_birth"]).days
            doses = progress.get((p["patient_id"], v["vaccine_id"]), (0, None))[0]
            limit = v.get("max_start_age_days")
            in_window = age_days >= (v.get("first_dose_age_days") or 0) and (limit is None or age_days <= limit)
            if doses == 0 and not in_window:
                continue
            eligible += 1
            if doses >= v["doses_required"]:
                completed += 1
            elif doses > 0:
                in_progress += 1
        rows.append({"vaccine_id": v["vaccine_id"], "vaccine": v["name"], "eligible": eligible,
                     "completed": completed, "in_progress": in_progress,
                     "not_started": eligible - completed - in_progress,
                     "coverage_pct": round(100.0 * completed / eligible, 1) if eligible else 0.0})
    return rows


CSV_PATIENT_COLUMNS = ["first_name", "last_name", "date_of_birth", "gender", "phone",
                       "guardian_name", "guardian_phone", "district", "address",
                       "national_id", "email", "notes"]
_CSV_ALIASES = {"firstname": "first_name", "first": "first_name", "given_name": "first_name",
                "lastname": "last_name", "last": "last_name", "surname": "last_name",
                "family_name": "last_name", "dob": "date_of_birth", "birth_date": "date_of_birth",
                "birthdate": "date_of_birth", "sex": "gender", "mobile": "phone",
                "telephone": "phone", "guardian": "guardian_name", "parent": "guardian_name",
                "id_number": "national_id", "nin": "national_id"}


def parse_date_text(text: str) -> date:
    """Accepts 2024-03-31, 31/03/2024 and 31-03-2024 (day first)."""
    text = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{text}' is not a valid date (use YYYY-MM-DD or DD/MM/YYYY).")


def parse_gender_text(text: str) -> str:
    t = (text or "").strip().lower()
    if t in ("m", "male", "man", "boy"):
        return "M"
    if t in ("f", "female", "woman", "girl"):
        return "F"
    if t in ("o", "other", "unspecified", "unknown", "x", "non-binary"):
        return "O"
    raise ValueError(f"'{text}' is not a valid gender (use M, F or O).")


def normalise_csv_headers(headers: list[str]) -> list[str]:
    out = []
    for h in headers:
        key = re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")
        out.append(_CSV_ALIASES.get(key, key))
    return out


def patient_from_csv_row(row: dict) -> Patient:
    """Validate one CSV row with exactly the same rules as the data-entry form."""
    for needed in ("first_name", "last_name", "date_of_birth", "gender"):
        if not (row.get(needed) or "").strip():
            raise ValueError(f"'{needed}' is empty.")
    return Patient.build(
        first_name=row["first_name"], last_name=row["last_name"],
        date_of_birth=parse_date_text(row["date_of_birth"]), gender=parse_gender_text(row["gender"]),
        phone=row.get("phone"), guardian_name=row.get("guardian_name"),
        guardian_phone=row.get("guardian_phone"), district=row.get("district"),
        address=row.get("address"), national_id=row.get("national_id"),
        email=row.get("email"), notes=row.get("notes"))


@dataclass
class ImportResult:
    total: int = 0
    imported: int = 0
    errors: list = field(default_factory=list)          # [(line_number, message)]


def build_certificate_html(data: dict) -> str:
    """Printable immunization certificate (HTML). 'data' comes from issue_certificate()."""
    p = data["patient"]
    rows = "".join(
        "<tr><td>{vaccine}</td><td align='center'>{dose}/{req}</td><td>{date}</td>"
        "<td>{batch}</td><td>{facility}</td></tr>".format(
            vaccine=escape(r["vaccine"]), dose=r["dose_number"], req=r["doses_required"],
            date=r["date_administered"], batch=escape(r.get("batch_number") or "-"),
            facility=escape(r["facility"]))
        for r in data["records"]) or "<tr><td colspan='5'>No vaccinations recorded.</td></tr>"
    dob = p["date_of_birth"]
    return f"""
    <div style="font-family: Arial, Helvetica, sans-serif; color:#1b2b34;">
      <h1 style="text-align:center; margin-bottom:0;">{escape(data['org_name'])}</h1>
      <h2 style="text-align:center; margin-top:4px; color:#0b6e6e;">Immunization Certificate</h2>
      <hr/>
      <table cellpadding="4" style="font-size:12pt;">
        <tr><td><b>Name</b></td><td>{escape(p['first_name'])} {escape(p['last_name'])}</td>
            <td><b>Date of birth</b></td><td>{dob}</td></tr>
        <tr><td><b>Gender</b></td><td>{GENDER_LABELS.get(p['gender'], p['gender'])}</td>
            <td><b>Patient No.</b></td><td>{p['patient_id']}</td></tr>
        <tr><td><b>Guardian</b></td><td>{escape(p.get('guardian_name') or '-')}</td>
            <td><b>District</b></td><td>{escape(p.get('district') or '-')}</td></tr>
      </table>
      <h3>Vaccinations</h3>
      <table border="1" cellspacing="0" cellpadding="5" width="100%" style="border-collapse:collapse; font-size:11pt;">
        <tr style="background:#e6f2f2;"><th>Vaccine</th><th>Dose</th><th>Date given</th><th>Batch</th><th>Facility</th></tr>
        {rows}
      </table>
      <p style="margin-top:24px; font-size:10pt;">
        Issued: {data['issued_at']:%Y-%m-%d %H:%M} &nbsp;|&nbsp;
        Verification code: <b>{escape(data['code'])}</b><br/>
        Voided or cancelled entries are not shown. This certificate can be verified in {APP_NAME}
        using the code above.
      </p>
    </div>"""


# =====================================================================
# 7. SERVICES  (connect the domain classes to PostgreSQL)
# =====================================================================
def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _text(value) -> str | None:
    value = (value or "").strip() if isinstance(value, str) else value
    return value or None


class Repository(ABC):
    """Interface every repository implements (CRUD)."""

    @abstractmethod
    def add(self, item): ...

    @abstractmethod
    def update(self, item): ...

    @abstractmethod
    def delete(self, item_id): ...


# ------------------------------------------------------------------ auth
_DUMMY_HASH: str | None = None


class AuthService:
    """Login, lock-out after repeated failures, current user, permission checks."""
    LOCK_AFTER = 5
    LOCK_MINUTES = 15

    def __init__(self, db: DatabaseManager):
        self._db = db
        self.current_user: UserAccount | None = None

    @staticmethod
    def validate_username(username: str) -> str:
        username = (username or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{3,40}", username):
            raise ValueError("Username: 3-40 characters, letters, numbers and . _ - only.")
        return username

    def needs_first_admin(self) -> bool:
        return self._db.scalar("SELECT COUNT(*) FROM app_user") == 0

    def create_first_admin(self, username: str, full_name: str, password: str) -> None:
        if not self.needs_first_admin():
            raise AuthError("An administrator already exists.")
        username = self.validate_username(username)
        if not (full_name or "").strip():
            raise ValueError("Full name is required.")
        problem = validate_password_strength(password)
        if problem:
            raise ValueError(problem)
        self._db.execute(
            "INSERT INTO app_user (username, full_name, role, password_hash) VALUES (%s, %s, 'Admin', %s)",
            (username, full_name.strip(), hash_password(password)))
        log.info("First administrator '%s' created", username)

    def login(self, username: str, password: str) -> UserAccount:
        global _DUMMY_HASH
        row = self._db.fetch_one(
            "SELECT *, (locked_until IS NOT NULL AND locked_until > now()) AS is_locked "
            "FROM app_user WHERE lower(username) = lower(%s)", ((username or "").strip(),))
        if row is None:
            _DUMMY_HASH = _DUMMY_HASH or hash_password("dummy-password-1")
            verify_password(password, _DUMMY_HASH)               # keeps timing similar
            raise AuthError("Incorrect username or password.")
        if row["is_locked"]:
            raise AuthError(f"This account is locked after too many failed attempts. "
                            f"Try again in {self.LOCK_MINUTES} minutes or ask an administrator to unlock it.")
        if not verify_password(password, row["password_hash"]) or not row["is_active"]:
            self._db.execute(
                """UPDATE app_user SET failed_attempts = failed_attempts + 1,
                          locked_until = CASE WHEN failed_attempts + 1 >= %s
                                              THEN now() + make_interval(mins => %s)
                                              ELSE locked_until END
                    WHERE user_id = %s""", (self.LOCK_AFTER, self.LOCK_MINUTES, row["user_id"]))
            self._db.audit("session", "LOGIN_FAILED", row["user_id"], {"username": row["username"]})
            if not row["is_active"]:
                raise AuthError("This account has been deactivated. Contact an administrator.")
            raise AuthError("Incorrect username or password.")
        self._db.execute("UPDATE app_user SET failed_attempts = 0, locked_until = NULL, "
                         "last_login = now() WHERE user_id = %s", (row["user_id"],))
        self._db.user_id = row["user_id"]
        self.current_user = UserAccount.from_row(row)
        self._db.audit("session", "LOGIN", row["user_id"])
        return self.current_user

    def logout(self) -> None:
        if self.current_user:
            try:
                self._db.audit("session", "LOGOUT", self.current_user.user_id)
            except ImmunoError:
                pass
        self.current_user = None
        self._db.user_id = None

    def change_password(self, old_password: str, new_password: str) -> None:
        user = self.current_user
        if user is None:
            raise AuthError("Not logged in.")
        row = self._db.fetch_one("SELECT password_hash FROM app_user WHERE user_id = %s", (user.user_id,))
        if not row or not verify_password(old_password, row["password_hash"]):
            raise AuthError("The current password is not correct.")
        problem = validate_password_strength(new_password)
        if problem:
            raise ValueError(problem)
        self._db.execute("UPDATE app_user SET password_hash = %s, must_change_password = FALSE "
                         "WHERE user_id = %s", (hash_password(new_password), user.user_id))
        user.must_change_password = False
        self._db.audit("session", "PASSWORD_CHANGED", user.user_id)

    def can(self, permission: str) -> bool:
        return bool(self.current_user and self.current_user.can(permission))

    def require(self, permission: str) -> None:
        if not self.can(permission):
            role = self.current_user.role if self.current_user else "nobody"
            raise PermissionDenied(f"Your role ({role}) is not allowed to do this.")


# -------------------------------------------------------------- patients
PATIENT_INSERT_SQL = """
    INSERT INTO patient (first_name, last_name, date_of_birth, gender, phone, email, national_id,
                         guardian_name, guardian_phone, district, address, notes, facility_id)
    VALUES (%(first_name)s, %(last_name)s, %(date_of_birth)s, %(gender)s, %(phone)s, %(email)s,
            %(national_id)s, %(guardian_name)s, %(guardian_phone)s, %(district)s, %(address)s,
            %(notes)s, %(facility_id)s)
    RETURNING patient_id"""


class PatientRepository(Repository):
    def __init__(self, db: DatabaseManager, auth: AuthService):
        self._db, self._auth = db, auth

    def search(self, term: str = "", district: str | None = None, include_archived: bool = False,
               limit: int = 500) -> list[Patient]:
        """Server-side search: every word must match name, phone, ID, guardian or district."""
        self._auth.require("patients.view")
        where, params = [], []
        for token in (term or "").split():
            like = f"%{_escape_like(token)}%"
            where.append("(p.first_name ILIKE %s OR p.last_name ILIKE %s OR p.phone ILIKE %s "
                         "OR p.national_id ILIKE %s OR p.guardian_name ILIKE %s OR p.district ILIKE %s "
                         "OR p.patient_id::TEXT = %s)")
            params += [like] * 6 + [token]
        if district:
            where.append("p.district = %s")
            params.append(district)
        if not include_archived:
            where.append("NOT p.is_archived")
        sql = "SELECT p.* FROM patient p"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY lower(p.last_name), lower(p.first_name), p.patient_id LIMIT %s"
        params.append(limit)
        return [Patient.from_row(r) for r in self._db.fetch_all(sql, params)]

    def get(self, patient_id: int) -> Patient | None:
        self._auth.require("patients.view")
        row = self._db.fetch_one("SELECT * FROM patient WHERE patient_id = %s", (patient_id,))
        return Patient.from_row(row) if row else None

    def count(self, include_archived: bool = False) -> int:
        sql = "SELECT COUNT(*) FROM patient" + ("" if include_archived else " WHERE NOT is_archived")
        return self._db.scalar(sql)

    def districts(self) -> list[str]:
        rows = self._db.fetch_all("SELECT DISTINCT district FROM patient WHERE district IS NOT NULL ORDER BY 1")
        return [r["district"] for r in rows]

    def add(self, patient: Patient) -> Patient:
        self._auth.require("patients.edit")
        data = patient.to_dict()
        if data["facility_id"] is None and self._auth.current_user:
            data["facility_id"] = self._auth.current_user.facility_id
        row = self._db.execute(PATIENT_INSERT_SQL, data, returning=True)
        patient.patient_id = row["patient_id"]
        return patient

    def update(self, patient: Patient) -> None:
        self._auth.require("patients.edit")
        self._db.execute(
            """UPDATE patient SET first_name=%(first_name)s, last_name=%(last_name)s,
                      date_of_birth=%(date_of_birth)s, gender=%(gender)s, phone=%(phone)s,
                      email=%(email)s, national_id=%(national_id)s, guardian_name=%(guardian_name)s,
                      guardian_phone=%(guardian_phone)s, district=%(district)s, address=%(address)s,
                      notes=%(notes)s
                WHERE patient_id=%(patient_id)s""", patient.to_dict())

    def set_archived(self, patient_id: int, archived: bool) -> None:
        self._auth.require("patients.archive")
        self._db.execute("UPDATE patient SET is_archived = %s WHERE patient_id = %s", (archived, patient_id))

    def delete(self, patient_id: int) -> None:
        """Permanent delete (administrators only). Patients with vaccination records are
        protected by the database and must be archived instead."""
        self._auth.require("patients.delete")
        self._db.execute("DELETE FROM patient WHERE patient_id = %s", (patient_id,))

    def display(self, term: str = "") -> None:
        for patient in self.search(term):
            print(patient.printable())


# ---------------------------------------------------------- vaccinations
class VaccinationService:
    def __init__(self, db: DatabaseManager, auth: AuthService):
        self._db, self._auth = db, auth

    # lookups ----------------------------------------------------------
    def vaccines(self, active_only: bool = True) -> list[Vaccine]:
        sql = "SELECT * FROM vaccine" + (" WHERE is_active" if active_only else "") + " ORDER BY name"
        return [Vaccine.from_row(r) for r in self._db.fetch_all(sql)]

    def facilities(self, active_only: bool = True) -> list[Facility]:
        sql = "SELECT * FROM facility" + (" WHERE is_active" if active_only else "") + " ORDER BY name"
        return [Facility(r["name"], r["district"], r["address"], r["facility_id"], r["phone"],
                         r["is_active"]) for r in self._db.fetch_all(sql)]

    def workers(self, active_only: bool = True, facility_id: int | None = None) -> list[HealthWorker]:
        where, params = [], []
        if active_only:
            where.append("is_active")
        if facility_id:
            where.append("facility_id = %s")
            params.append(facility_id)
        sql = "SELECT * FROM health_worker" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY full_name"
        return [HealthWorker.from_row(r) for r in self._db.fetch_all(sql, params or None)]

    def batches_for(self, facility_id: int, vaccine_id: int, on_date: date | None = None) -> list[dict]:
        return self._db.fetch_all(
            """SELECT batch_id, batch_number, expiry_date, quantity FROM stock_batch
                WHERE facility_id = %s AND vaccine_id = %s AND quantity > 0 AND expiry_date >= %s
                ORDER BY expiry_date, batch_id""", (facility_id, vaccine_id, on_date or date.today()))

    # recording --------------------------------------------------------
    def record(self, patient_id: int, vaccine_id: int, worker_id: int, dose: int, when: date, *,
               batch_id: int | None = None, site: str | None = None, notes: str | None = None,
               override_reason: str | None = None) -> int:
        """Calls the stored procedure sp_record_vaccination. The DATABASE validates dose order,
        interval, expiry and stock, picks the batch (earliest expiry first) and reduces stock
        in the same transaction."""
        self._auth.require("vax.record")
        override_reason = _text(override_reason)
        if override_reason:
            self._auth.require("vax.override")
        row = self._db.execute(
            "CALL sp_record_vaccination(%s, %s, %s, %s, %s, %s, %s, %s, %s, NULL::INT)",
            (patient_id, vaccine_id, worker_id, dose, when, batch_id, _text(site), _text(notes),
             override_reason), returning=True)
        return row["p_record_id"]

    def void(self, record_id: int, reason: str, restock: bool = False) -> None:
        """Records are never deleted: a voided record stays visible, with who and why."""
        self._auth.require("vax.void")
        if not (reason or "").strip():
            raise ValueError("Please give a reason for voiding this record.")
        self._db.execute("CALL sp_void_vaccination(%s, %s, %s)", (record_id, reason.strip(), bool(restock)))

    # reading ----------------------------------------------------------
    def history(self, patient_id: int | None = None, include_voided: bool = True,
                limit: int = 1000) -> list[dict]:
        self._auth.require("vax.view")
        where, params = [], []
        if patient_id:
            where.append("patient_id = %s")
            params.append(patient_id)
        if not include_voided:
            where.append("status = 'valid'")
        sql = "SELECT * FROM v_vaccination_history"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += (" ORDER BY date_administered, vaccine, dose_number, record_id" if patient_id
                else " ORDER BY date_administered DESC, record_id DESC")
        sql += " LIMIT %s"
        params.append(limit)
        return self._db.fetch_all(sql, params)

    def progress(self, patient_id: int | None = None) -> list[dict]:
        self._auth.require("vax.view")
        if patient_id:
            return self._db.fetch_all("SELECT * FROM v_patient_progress WHERE patient_id = %s ORDER BY vaccine",
                                      (patient_id,))
        return self._db.fetch_all("SELECT * FROM v_patient_progress ORDER BY patient_name, vaccine")

    def dose_summary(self, patient_id: int, vaccine: Vaccine) -> dict:
        """What is the next dose for this patient, and when is it allowed / recommended?"""
        rows = self._db.fetch_all(
            """SELECT dose_number, date_administered FROM vaccination_record
                WHERE patient_id = %s AND vaccine_id = %s AND status = 'valid' ORDER BY dose_number""",
            (patient_id, vaccine.vaccine_id))
        given = {r["dose_number"]: r["date_administered"] for r in rows}
        next_dose = 1
        while next_dose in given:
            next_dose += 1
        previous = given.get(next_dose - 1)
        return {
            "received": len(given), "required": vaccine.doses_required, "max_doses": vaccine.max_doses,
            "next_dose": min(next_dose, vaccine.max_doses),
            "series_complete": len(given) >= vaccine.doses_required,
            "at_maximum": next_dose > vaccine.max_doses,
            "earliest_allowed": vaccine.earliest_next_dose(previous) if previous else None,
            "recommended": vaccine.next_dose_due(previous) if previous else None,
            "last_dose_date": max(given.values()) if given else None,
        }

    # adverse events ---------------------------------------------------
    def report_adverse_event(self, record_id: int, onset_date: date, severity: str,
                             description: str, outcome: str = "Unknown") -> int:
        self._auth.require("adverse.report")
        if not (description or "").strip():
            raise ValueError("Please describe what happened.")
        row = self._db.execute("CALL sp_report_adverse_event(%s, %s, %s, %s, %s, NULL::INT)",
                               (record_id, onset_date, severity, description.strip(), outcome), returning=True)
        return row["p_event_id"]

    def adverse_events(self, patient_id: int | None = None, days: int | None = None) -> list[dict]:
        self._auth.require("vax.view")
        where, params = [], []
        if patient_id:
            where.append("p.patient_id = %s")
            params.append(patient_id)
        if days:
            where.append("a.reported_at >= now() - make_interval(days => %s)")
            params.append(days)
        sql = """SELECT a.event_id, a.record_id, p.patient_id, p.first_name || ' ' || p.last_name AS patient_name,
                        v.name AS vaccine, r.dose_number, r.date_administered, a.onset_date,
                        a.severity, a.description, a.outcome, a.reported_at
                   FROM adverse_event a
                   JOIN vaccination_record r ON r.record_id = a.record_id
                   JOIN patient p ON p.patient_id = r.patient_id
                   JOIN vaccine v ON v.vaccine_id = r.vaccine_id"""
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self._db.fetch_all(sql + " ORDER BY a.reported_at DESC", params or None)

    # certificates -----------------------------------------------------
    def issue_certificate(self, patient_id: int) -> dict:
        self._auth.require("certificate.issue")
        patient = self._db.fetch_one("SELECT * FROM patient WHERE patient_id = %s", (patient_id,))
        if patient is None:
            raise ImmunoError("Patient not found.")
        records = [r for r in self.history(patient_id, include_voided=False)]
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        issued = None
        for _ in range(5):
            code = "IC-" + "".join(secrets.choice(alphabet) for _ in range(10))
            try:
                issued = self._db.execute(
                    "INSERT INTO certificate (patient_id, code, issued_by) "
                    "VALUES (%s, %s, fn_current_user_id()) RETURNING issued_at", (patient_id, code),
                    returning=True)
                break
            except DatabaseError:
                continue
        if issued is None:
            raise ImmunoError("Could not create a unique certificate code. Please try again.")
        org = self._db.scalar("SELECT value FROM app_setting WHERE key = 'org_name'") or "Immunization Programme"
        self._db.audit("certificate", "ISSUED", patient_id, {"code": code})
        return {"patient": patient, "records": records, "org_name": org, "code": code,
                "issued_at": issued["issued_at"]}

    def verify_certificate(self, code: str) -> dict | None:
        return self._db.fetch_one(
            """SELECT c.code, c.issued_at, p.patient_id, p.first_name || ' ' || p.last_name AS patient_name,
                      p.date_of_birth
                 FROM certificate c JOIN patient p ON p.patient_id = c.patient_id
                WHERE c.code = %s""", ((code or "").strip().upper(),))


# ----------------------------------------------------------------- stock
class StockService:
    def __init__(self, db: DatabaseManager, auth: AuthService):
        self._db, self._auth = db, auth

    def levels(self) -> list[dict]:
        self._auth.require("stock.view")
        return self._db.fetch_all("SELECT * FROM v_stock_levels ORDER BY facility, vaccine")

    def batches(self, include_empty: bool = False, facility_id: int | None = None) -> list[dict]:
        self._auth.require("stock.view")
        where, params = [], []
        if not include_empty:
            where.append("quantity > 0")
        if facility_id:
            where.append("facility_id = %s")
            params.append(facility_id)
        sql = "SELECT * FROM v_batch_overview"
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self._db.fetch_all(sql + " ORDER BY expiry_date, facility, vaccine", params or None)

    def receive(self, facility_id: int, vaccine_id: int, batch_number: str, expiry_date: date,
                quantity: int, supplier: str | None = None, note: str | None = None) -> int:
        """Calls sp_receive_stock: add doses to a batch (created if new), written to the ledger."""
        self._auth.require("stock.manage")
        batch_number = (batch_number or "").strip()
        if not batch_number:
            raise ValueError("A batch (lot) number is required.")
        if quantity < 1:
            raise ValueError("The quantity must be at least 1.")
        if expiry_date <= date.today():
            raise ValueError("This batch is already expired - it cannot be received into stock.")
        row = self._db.execute("CALL sp_receive_stock(%s, %s, %s, %s, %s, %s, %s, NULL::INT)",
                               (facility_id, vaccine_id, batch_number, expiry_date, quantity,
                                _text(supplier), _text(note)), returning=True)
        return row["p_batch_id"]

    def adjust(self, batch_id: int, delta: int, reason: str = "adjustment", note: str | None = None) -> int:
        """Calls sp_adjust_stock: correct a count (stock-take, loss, breakage). Returns the new quantity."""
        self._auth.require("stock.manage")
        if reason not in ("adjustment", "discarded"):
            raise ValueError("Unknown adjustment reason.")
        if delta == 0:
            raise ValueError("The change cannot be zero.")
        if not _text(note):
            raise ValueError("Please add a short note explaining the adjustment.")
        row = self._db.execute("CALL sp_adjust_stock(%s, %s, %s, %s, NULL::INT)",
                               (batch_id, delta, reason, note.strip()), returning=True)
        return row["p_new_quantity"]

    def discard_expired(self, facility_id: int | None = None) -> int:
        """Calls sp_discard_expired: write off every expired batch that still has doses."""
        self._auth.require("stock.manage")
        row = self._db.execute("CALL sp_discard_expired(%s, NULL::INT)", (facility_id,), returning=True)
        return row["p_doses"] or 0

    def movements(self, batch_id: int | None = None, limit: int = 300) -> list[dict]:
        self._auth.require("stock.view")
        sql = """SELECT m.movement_id, m.created_at, f.name AS facility, v.name AS vaccine, b.batch_number,
                        m.change_qty, m.reason, m.note, u.username AS by_user, m.record_id
                   FROM stock_movement m
                   JOIN stock_batch b ON b.batch_id = m.batch_id
                   JOIN facility f ON f.facility_id = b.facility_id
                   JOIN vaccine  v ON v.vaccine_id  = b.vaccine_id
                   LEFT JOIN app_user u ON u.user_id = m.user_id"""
        params: list = []
        if batch_id:
            sql += " WHERE m.batch_id = %s"
            params.append(batch_id)
        sql += " ORDER BY m.created_at DESC, m.movement_id DESC LIMIT %s"
        params.append(limit)
        return self._db.fetch_all(sql, params)


# ----------------------------------------------------------------- admin
SETTING_SPECS = {                      # key -> (type, minimum, maximum)
    "org_name": ("text", None, None),
    "guardian_required_under_age": ("int", 0, 25),
    "enforce_schedule": ("bool", None, None),
    "allow_without_stock": ("bool", None, None),
    "low_stock_threshold": ("int", 0, 100000),
    "expiry_warning_days": ("int", 1, 365),
    "due_soon_days": ("int", 1, 120),
    "idle_timeout_minutes": ("int", 0, 480),
}


class AdminService:
    """Facilities, vaccines, health workers, user accounts, settings, audit trail."""

    FACILITY_COLS = ("name", "district", "address", "phone", "is_active")
    VACCINE_COLS = ("name", "disease", "manufacturer", "route", "doses_required", "max_doses",
                    "min_interval_days", "recommended_interval_days", "first_dose_age_days",
                    "max_start_age_days", "is_routine", "is_active", "notes")
    WORKER_COLS = ("full_name", "role", "phone", "license_number", "facility_id", "is_active")

    def __init__(self, db: DatabaseManager, auth: AuthService):
        self._db, self._auth = db, auth

    def _save(self, table: str, pk: str, item_id, data: dict, columns: tuple) -> int:
        cols = [c for c in columns if c in data]
        if item_id is None:
            sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
                   f"RETURNING {pk}")
            params = [data[c] for c in cols]
        else:
            sql = f"UPDATE {table} SET {', '.join(c + ' = %s' for c in cols)} WHERE {pk} = %s RETURNING {pk}"
            params = [data[c] for c in cols] + [item_id]
        row = self._db.execute(sql, params, returning=True)
        if row is None:
            raise ImmunoError("The item was not found.")
        return row[pk]

    # facilities -------------------------------------------------------
    def list_facilities(self) -> list[dict]:
        return self._db.fetch_all("SELECT * FROM facility ORDER BY is_active DESC, name")

    def save_facility(self, data: dict, facility_id: int | None = None) -> int:
        self._auth.require("admin.catalog")
        data = {k: (v.strip() or None if isinstance(v, str) else v) for k, v in data.items()}
        if not data.get("name") or not data.get("district"):
            raise ValueError("Facility name and district are required.")
        return self._save("facility", "facility_id", facility_id, data, self.FACILITY_COLS)

    # vaccines ---------------------------------------------------------
    def list_vaccines(self) -> list[dict]:
        return self._db.fetch_all("SELECT * FROM vaccine ORDER BY is_active DESC, name")

    def save_vaccine(self, data: dict, vaccine_id: int | None = None) -> int:
        self._auth.require("admin.catalog")
        data = {k: (v.strip() or None if isinstance(v, str) else v) for k, v in data.items()}
        if not data.get("name"):
            raise ValueError("Vaccine name is required.")
        required = int(data.get("doses_required") or 1)
        if required < 1:
            raise ValueError("A vaccine needs at least one dose.")
        data["doses_required"] = required
        data["max_doses"] = max(int(data.get("max_doses") or required), required)
        return self._save("vaccine", "vaccine_id", vaccine_id, data, self.VACCINE_COLS)

    # health workers ---------------------------------------------------
    def list_workers(self) -> list[dict]:
        return self._db.fetch_all(
            "SELECT w.*, f.name AS facility FROM health_worker w "
            "JOIN facility f ON f.facility_id = w.facility_id ORDER BY w.is_active DESC, w.full_name")

    def save_worker(self, data: dict, worker_id: int | None = None) -> int:
        self._auth.require("admin.catalog")
        data = {k: (v.strip() or None if isinstance(v, str) else v) for k, v in data.items()}
        if not data.get("full_name") or not data.get("role"):
            raise ValueError("Full name and role are required.")
        if not data.get("facility_id"):
            raise ValueError("Choose the facility where this person works.")
        if data.get("phone") and not Person.is_valid_phone(data["phone"]):
            raise ValueError("The phone number does not look valid.")
        return self._save("health_worker", "worker_id", worker_id, data, self.WORKER_COLS)

    # users ------------------------------------------------------------
    def list_users(self) -> list[dict]:
        self._auth.require("admin.users")
        return self._db.fetch_all(
            """SELECT u.user_id, u.username, u.full_name, u.role, u.facility_id, f.name AS facility,
                      u.is_active, u.last_login, u.failed_attempts,
                      (u.locked_until IS NOT NULL AND u.locked_until > now()) AS is_locked
                 FROM app_user u LEFT JOIN facility f ON f.facility_id = u.facility_id
                ORDER BY u.is_active DESC, lower(u.username)""")

    def _other_active_admins(self, user_id: int | None) -> int:
        return self._db.scalar("SELECT COUNT(*) FROM app_user WHERE role = 'Admin' AND is_active "
                               "AND user_id IS DISTINCT FROM %s", (user_id,))

    def create_user(self, username: str, full_name: str, role: str, password: str,
                    facility_id: int | None = None) -> int:
        self._auth.require("admin.users")
        username = AuthService.validate_username(username)
        if role not in ROLES:
            raise ValueError("Choose a role.")
        if not (full_name or "").strip():
            raise ValueError("Full name is required.")
        problem = validate_password_strength(password)
        if problem:
            raise ValueError(problem)
        row = self._db.execute(
            "INSERT INTO app_user (username, full_name, role, password_hash, facility_id, must_change_password) "
            "VALUES (%s, %s, %s, %s, %s, TRUE) RETURNING user_id",
            (username, full_name.strip(), role, hash_password(password), facility_id), returning=True)
        self._db.audit("app_user", "CREATED", row["user_id"], {"username": username, "role": role})
        return row["user_id"]

    def update_user(self, user_id: int, full_name: str, role: str, facility_id: int | None,
                    is_active: bool) -> None:
        self._auth.require("admin.users")
        if role not in ROLES:
            raise ValueError("Choose a role.")
        current = self._db.fetch_one("SELECT role, is_active FROM app_user WHERE user_id = %s", (user_id,))
        if current is None:
            raise ImmunoError("User not found.")
        if current["role"] == "Admin" and current["is_active"] and (role != "Admin" or not is_active):
            if self._other_active_admins(user_id) < 1:
                raise ImmunoError("At least one active administrator is required.")
        self._db.execute("UPDATE app_user SET full_name = %s, role = %s, facility_id = %s, is_active = %s "
                         "WHERE user_id = %s", (full_name.strip(), role, facility_id, is_active, user_id))
        self._db.audit("app_user", "UPDATED", user_id, {"role": role, "is_active": is_active})

    def reset_password(self, user_id: int, new_password: str) -> None:
        self._auth.require("admin.users")
        problem = validate_password_strength(new_password)
        if problem:
            raise ValueError(problem)
        self._db.execute("UPDATE app_user SET password_hash = %s, must_change_password = TRUE, "
                         "failed_attempts = 0, locked_until = NULL WHERE user_id = %s",
                         (hash_password(new_password), user_id))
        self._db.audit("app_user", "PASSWORD_RESET", user_id)

    def unlock_user(self, user_id: int) -> None:
        self._auth.require("admin.users")
        self._db.execute("UPDATE app_user SET failed_attempts = 0, locked_until = NULL WHERE user_id = %s",
                         (user_id,))
        self._db.audit("app_user", "UNLOCKED", user_id)

    # settings ---------------------------------------------------------
    def settings(self) -> list[dict]:
        return self._db.fetch_all("SELECT key, value, description FROM app_setting ORDER BY key")

    def settings_dict(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self.settings()}

    def set_setting(self, key: str, value) -> None:
        self._auth.require("admin.settings")
        if key not in SETTING_SPECS:
            raise ValueError(f"Unknown setting '{key}'.")
        kind, low, high = SETTING_SPECS[key]
        if kind == "int":
            try:
                number = int(str(value).strip())
            except ValueError:
                raise ValueError(f"'{key}' must be a whole number.") from None
            if not low <= number <= high:
                raise ValueError(f"'{key}' must be between {low} and {high}.")
            value = str(number)
        elif kind == "bool":
            value = "true" if str(value).strip().lower() in ("1", "true", "yes", "on") else "false"
        else:
            value = str(value).strip()
            if not value:
                raise ValueError(f"'{key}' cannot be empty.")
        self._db.execute("UPDATE app_setting SET value = %s, updated_at = now() WHERE key = %s", (value, key))

    # audit trail ------------------------------------------------------
    def audit_log(self, limit: int = 500, table: str | None = None, text: str | None = None) -> list[dict]:
        self._auth.require("audit.view")
        where, params = [], []
        if table:
            where.append("table_name = %s")
            params.append(table)
        if text:
            like = f"%{_escape_like(text.strip())}%"
            where.append("(COALESCE(username, '') ILIKE %s OR table_name ILIKE %s OR action ILIKE %s "
                         "OR COALESCE(new_data::TEXT, '') ILIKE %s OR COALESCE(old_data::TEXT, '') ILIKE %s)")
            params += [like] * 5
        sql = ("SELECT audit_id, created_at, username, table_name, action, row_id, "
               "LEFT(COALESCE(old_data::TEXT, ''), 400) AS old_data, "
               "LEFT(COALESCE(new_data::TEXT, ''), 400) AS new_data FROM audit_log")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY audit_id DESC LIMIT %s"
        params.append(limit)
        return self._db.fetch_all(sql, params)

    def audit_tables(self) -> list[str]:
        self._auth.require("audit.view")
        return [r["table_name"] for r in self._db.fetch_all("SELECT DISTINCT table_name FROM audit_log ORDER BY 1")]


# --------------------------------------------------------------- reports
def last_months(n: int, today: date | None = None) -> list[str]:
    """['2026-01', ..., '2026-12'] - the last n calendar months ending with this one."""
    today = today or date.today()
    year, month, out = today.year, today.month, []
    for _ in range(n):
        out.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return out[::-1]


def _csv_cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ", timespec="seconds") if isinstance(value, datetime) else value.isoformat()
    return "" if value is None else value


class ReportService:
    EXPORT_TABLES = {
        "patients": "SELECT * FROM patient ORDER BY patient_id",
        "vaccines": "SELECT * FROM vaccine ORDER BY vaccine_id",
        "facilities": "SELECT * FROM facility ORDER BY facility_id",
        "health_workers": "SELECT * FROM health_worker ORDER BY worker_id",
        "vaccination_records": "SELECT * FROM vaccination_record ORDER BY record_id",
        "stock_batches": "SELECT * FROM stock_batch ORDER BY batch_id",
        "stock_movements": "SELECT * FROM stock_movement ORDER BY movement_id",
        "adverse_events": "SELECT * FROM adverse_event ORDER BY event_id",
        "users": "SELECT user_id, username, full_name, role, facility_id, is_active, last_login, created_at "
                 "FROM app_user ORDER BY user_id",
        "audit_log": "SELECT * FROM audit_log ORDER BY audit_id",
    }

    def __init__(self, db: DatabaseManager, auth: AuthService):
        self._db, self._auth = db, auth

    # shared inputs ----------------------------------------------------
    def _patients(self, district: str | None = None) -> list[dict]:
        sql = ("SELECT patient_id, first_name, last_name, date_of_birth, district, phone, "
               "guardian_name, guardian_phone FROM patient WHERE NOT is_archived")
        params = None
        if district:
            sql += " AND district = %s"
            params = (district,)
        return self._db.fetch_all(sql, params)

    def _vaccines(self) -> list[dict]:
        return self._db.fetch_all("SELECT * FROM vaccine WHERE is_active ORDER BY name")

    def _progress(self) -> dict:
        rows = self._db.fetch_all(
            "SELECT patient_id, vaccine_id, COUNT(*)::INT AS doses, MAX(date_administered) AS last_dose "
            "FROM vaccination_record WHERE status = 'valid' GROUP BY patient_id, vaccine_id")
        return {(r["patient_id"], r["vaccine_id"]): (r["doses"], r["last_dose"]) for r in rows}

    def _soon_days(self) -> int:
        return self._db.scalar("SELECT fn_setting_int('due_soon_days', 14)")

    # analytics --------------------------------------------------------
    def due_list(self, district: str | None = None, vaccine_id: int | None = None,
                 include_upcoming: bool = False) -> list[dict]:
        self._auth.require("vax.view")
        vaccines = self._vaccines()
        if vaccine_id:
            vaccines = [v for v in vaccines if v["vaccine_id"] == vaccine_id]
        return compute_due_list(self._patients(district), vaccines, self._progress(),
                                soon_days=self._soon_days(), include_upcoming=include_upcoming)

    def coverage(self, district: str | None = None) -> list[dict]:
        self._auth.require("reports.view")
        return compute_coverage(self._patients(district), self._vaccines(), self._progress())

    def monthly_trend(self, months: int = 12) -> list[tuple[str, int]]:
        self._auth.require("reports.view")
        rows = self._db.fetch_all(
            """SELECT to_char(date_trunc('month', date_administered), 'YYYY-MM') AS month, COUNT(*)::INT AS doses
                 FROM vaccination_record
                WHERE status = 'valid'
                  AND date_administered >= date_trunc('month', CURRENT_DATE) - make_interval(months => %s)
                GROUP BY 1""", (months - 1,))
        counts = {r["month"]: r["doses"] for r in rows}
        return [(m, counts.get(m, 0)) for m in last_months(months)]

    def by_facility(self, days: int = 365) -> list[dict]:
        self._auth.require("reports.view")
        return self._db.fetch_all(
            """SELECT f.name AS facility, COUNT(*)::INT AS doses
                 FROM vaccination_record r JOIN facility f ON f.facility_id = r.facility_id
                WHERE r.status = 'valid' AND r.date_administered >= CURRENT_DATE - %s
                GROUP BY f.name ORDER BY doses DESC, f.name""", (days,))

    def by_vaccine(self, days: int = 365) -> list[dict]:
        self._auth.require("reports.view")
        return self._db.fetch_all(
            """SELECT v.name AS vaccine, COUNT(*)::INT AS doses
                 FROM vaccination_record r JOIN vaccine v ON v.vaccine_id = r.vaccine_id
                WHERE r.status = 'valid' AND r.date_administered >= CURRENT_DATE - %s
                GROUP BY v.name ORDER BY doses DESC, v.name""", (days,))

    def dashboard(self) -> dict:
        self._auth.require("reports.view")
        kpi = self._db.fetch_one(
            """SELECT
                 (SELECT COUNT(*) FROM patient WHERE NOT is_archived)::INT AS patients_total,
                 (SELECT COUNT(*) FROM vaccination_record WHERE status = 'valid')::INT AS vaccinations_total,
                 (SELECT COUNT(*) FROM vaccination_record WHERE status = 'valid'
                     AND date_administered >= CURRENT_DATE - 29)::INT AS vaccinations_30d,
                 (SELECT COUNT(*) FROM vaccination_record WHERE status = 'valid'
                     AND date_administered = CURRENT_DATE)::INT AS vaccinations_today,
                 (SELECT COUNT(*) FROM v_stock_levels WHERE stock_status <> 'OK')::INT AS stock_alerts,
                 (SELECT COUNT(*) FROM v_batch_overview WHERE batch_status = 'EXPIRING')::INT AS expiring_batches,
                 (SELECT COUNT(*) FROM v_batch_overview WHERE batch_status = 'EXPIRED')::INT AS expired_batches,
                 (SELECT COUNT(*) FROM adverse_event
                     WHERE reported_at >= now() - interval '30 days')::INT AS adverse_30d""")
        due = self.due_list()
        kpi["overdue"] = sum(1 for d in due if d["status"] == "Overdue")
        kpi["due_soon"] = sum(1 for d in due if d["status"] == "Due soon")
        kpi["top_overdue"] = due[:8]
        kpi["trend"] = self.monthly_trend(12)
        kpi["coverage"] = self.coverage()
        kpi["low_stock"] = self._db.fetch_all(
            "SELECT facility, vaccine, usable_quantity, stock_status FROM v_stock_levels "
            "WHERE stock_status <> 'OK' ORDER BY usable_quantity, facility LIMIT 8")
        kpi["expiring"] = self._db.fetch_all(
            "SELECT facility, vaccine, batch_number, expiry_date, quantity, batch_status FROM v_batch_overview "
            "WHERE batch_status IN ('EXPIRING', 'EXPIRED') ORDER BY expiry_date LIMIT 8")
        return kpi

    # CSV export / import ----------------------------------------------
    @staticmethod
    def write_csv(path: str, rows: list[dict], columns: list[str] | None = None) -> int:
        """UTF-8 with BOM so Excel opens accents correctly. Returns the number of rows."""
        columns = columns or (list(rows[0].keys()) if rows else [])
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_csv_cell(row.get(c)) for c in columns])
        return len(rows)

    def export_rows(self, path: str, rows: list[dict], label: str) -> int:
        self._auth.require("reports.export")
        count = self.write_csv(path, rows)
        self._db.audit("export", "EXPORT", data={"what": label, "rows": count})
        return count

    def export_all(self, zip_path: str) -> dict[str, int]:
        """Every table as a CSV inside one ZIP file (administrators). Password hashes are never exported."""
        self._auth.require("admin.settings")
        counts = {}
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, sql in self.EXPORT_TABLES.items():
                rows = self._db.fetch_all(sql)
                buffer = io.StringIO()
                writer = csv.writer(buffer)
                columns = list(rows[0].keys()) if rows else []
                if columns:
                    writer.writerow(columns)
                    for row in rows:
                        writer.writerow([_csv_cell(row.get(c)) for c in columns])
                archive.writestr(f"{name}.csv", "\ufeff" + buffer.getvalue())
                counts[name] = len(rows)
        self._db.audit("export", "EXPORT_ALL", data=counts)
        return counts

    @staticmethod
    def write_patient_template(path: str) -> None:
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(CSV_PATIENT_COLUMNS)
            writer.writerow(["Aminata", "Kargbo", "2023-05-14", "F", "", "Mariama Kargbo", "+23276123456",
                             "Western Area Urban", "Kissy, Freetown", "", "", "Example row - delete me"])

    def import_patients_csv(self, path: str) -> ImportResult:
        """Bulk-register patients. Each row is validated with the same rules as the form;
        bad rows are reported (with line numbers) and good rows are saved."""
        self._auth.require("import.patients")
        result = ImportResult()
        facility_id = self._auth.current_user.facility_id if self._auth.current_user else None
        with open(path, newline="", encoding="utf-8-sig") as handle:
            sample = handle.read(4096)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(handle, dialect)
            try:
                headers = normalise_csv_headers(next(reader))
            except StopIteration:
                raise ImmunoError("The file is empty.") from None
            missing = [c for c in ("first_name", "last_name", "date_of_birth", "gender") if c not in headers]
            if missing:
                raise ImmunoError("The file is missing required column(s): " + ", ".join(missing) +
                                  ".\nUse 'Download template' to see the expected columns.")
            rows = [(n, dict(zip(headers, cells))) for n, cells in enumerate(reader, start=2)
                    if any((c or "").strip() for c in cells)]
        result.total = len(rows)
        with self._db.transaction() as cur:
            for line, row in rows:
                try:
                    patient = patient_from_csv_row(row)
                except ValueError as exc:
                    result.errors.append((line, str(exc)))
                    continue
                data = patient.to_dict()
                data["facility_id"] = facility_id
                try:
                    cur.execute("SAVEPOINT import_row")
                    cur.execute(PATIENT_INSERT_SQL, data)
                    cur.execute("RELEASE SAVEPOINT import_row")
                    result.imported += 1
                except psycopg2.Error as exc:                    # duplicate national ID, DB rule...
                    cur.execute("ROLLBACK TO SAVEPOINT import_row")
                    result.errors.append((line, friendly_message(exc)))
        self._db.audit("import", "IMPORT_PATIENTS", data={"imported": result.imported, "errors": len(result.errors)})
        return result


# =====================================================================
# 8. FACADE: the one object the frontend talks to
# =====================================================================
class ImmunoCoreBackend:
    """Starts the database (creating it if needed) and exposes every service."""

    def __init__(self, config: DbConfig | None = None, prefs: Preferences | None = None):
        setup_logging()
        self.prefs = prefs or Preferences()
        self.config = config or DbConfig.from_env(self.prefs)
        self.db = DatabaseManager(self.config)
        self.auth = AuthService(self.db)
        self.patients = PatientRepository(self.db, self.auth)
        self.vaccinations = VaccinationService(self.db, self.auth)
        self.stock = StockService(self.db, self.auth)
        self.admin = AdminService(self.db, self.auth)
        self.reports = ReportService(self.db, self.auth)
        self.status = ""
        self.schema_version = 0
        self.settings: dict[str, str] = {}

    def configure(self, config: DbConfig) -> None:
        """Use new connection settings (from the connection box) before retrying start()."""
        self.db.close()
        self.config = config
        self.db.config = config

    def start(self) -> str:
        """Create the database if missing, build/upgrade the schema, connect.
        Raises DatabaseError with a readable message when something is wrong."""
        created = self.db.ensure_database()
        result, self.schema_version = self.db.migrate()
        self.config.remember(self.prefs)
        self.refresh_runtime_settings()
        name = self.config.dbname
        if created:
            self.status = f"Created database '{name}' and built all tables."
        elif result == "installed":
            self.status = f"Built all tables in the empty database '{name}'."
        elif result == "upgraded":
            self.status = f"Upgraded database '{name}' to schema version {self.schema_version}."
        else:
            self.status = f"Connected to database '{name}'."
        if result == "installed" and self.config.seed_sample:
            self.status += " Sample data loaded."
        log.info(self.status)
        return self.status

    def refresh_runtime_settings(self) -> None:
        """Re-read the Settings table (called at start-up and after the admin changes settings)."""
        self.settings = self.admin.settings_dict()
        Patient.GUARDIAN_AGE = self.setting_int("guardian_required_under_age", 18)

    def setting_int(self, key: str, default: int) -> int:
        try:
            return int(self.settings.get(key, default))
        except (TypeError, ValueError):
            return default

    def close(self) -> None:
        self.auth.logout()
        self.db.close()


# =====================================================================
# SELF-TEST  (no database needed):  python backend.py --selftest
# =====================================================================
def selftest() -> int:
    checks = 0

    def ok(condition, label):
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(f"FAILED: {label}")

    def raises(exc_type, fn, label):
        try:
            fn()
        except exc_type:
            return ok(True, label)
        ok(False, label)

    today = date(2026, 6, 15)

    # passwords
    stored = hash_password("Correct-horse-9")
    ok(verify_password("Correct-horse-9", stored), "password verifies")
    ok(not verify_password("wrong-pass-1", stored), "wrong password rejected")
    ok(hash_password("same-pass-1") != hash_password("same-pass-1"), "hashes are salted")
    ok(validate_password_strength("short1") is not None, "short password rejected")
    ok(validate_password_strength("onlyletters") is not None, "letters-only password rejected")
    ok(validate_password_strength("Good-pass-1") is None, "good password accepted")

    # permissions
    admin = UserAccount("A", "B", "ab", "Admin")
    viewer = UserAccount("V", "W", "vw", "Viewer")
    clin = UserAccount("C", "D", "cd", "Clinician")
    ok(admin.can("admin.users") and admin.can("anything"), "admin can do everything")
    ok(viewer.can("patients.view") and not viewer.can("patients.edit"), "viewer is read-only")
    ok(clin.can("vax.void") and not clin.can("admin.users"), "clinician limited")

    # phone / names / patients
    ok(Person.is_valid_phone("+232 76 123-456"), "phone with separators")
    ok(not Person.is_valid_phone("12ab"), "bad phone")
    raises(ValueError, lambda: Patient("", "X", date(2000, 1, 1), "M"), "empty first name")
    raises(ValueError, lambda: Patient("A", "B", date(2000, 1, 1), "Z"), "bad gender")
    raises(ValueError, lambda: Patient("A", "B", date.today() + timedelta(days=1), "M"), "future dob")
    ok(Patient("A", "B", date(2000, 1, 1), "O").gender == "O", "gender 'O' allowed")
    Patient.GUARDIAN_AGE = 18
    kid = Patient.build(first_name="K", last_name="L", date_of_birth=date.today() - timedelta(days=400),
                        gender="F", guardian_name="Mum")
    ok(isinstance(kid, ChildPatient), "factory builds ChildPatient")
    raises(ValueError, lambda: Patient.build(first_name="K", last_name="L",
           date_of_birth=date.today() - timedelta(days=400), gender="F"), "child needs guardian")
    Patient.GUARDIAN_AGE = 0                                   # rule switched off in Settings
    free = Patient.build(first_name="K", last_name="L", date_of_birth=date.today() - timedelta(days=400), gender="F")
    ok(type(free) is Patient, "guardian rule can be disabled")
    Patient.GUARDIAN_AGE = 18
    ok(isinstance(Patient.from_row({"first_name": "K", "last_name": "L", "gender": "F",
                                    "date_of_birth": date.today() - timedelta(days=400)}), Patient),
       "legacy rows without guardian still load")
    ok(Patient.age_label(date(2026, 6, 5), today) == "10 days", "age in days")
    ok(Patient.age_label(date(2025, 12, 15), today) == "6 months", "age in months")
    ok(Patient.age_label(date(1990, 6, 16), today) == "35 years", "age in years")
    ok(Person.people_created() > 0, "class attribute counts people")
    ok("[Patient]" in Patient("A", "B", date(1990, 1, 1), "M").printable(), "mixin printable()")

    # vaccine rules
    v = Vaccine("MR", 2, 28, recommended_interval_days=270, max_doses=3)
    ok(v.max_doses == 3 and Vaccine.is_valid_dose(3, v.max_doses), "booster doses allowed")
    ok(v.next_dose_due(date(2026, 1, 1)) == date(2026, 9, 28), "recommended next dose")
    ok(v.earliest_next_dose(date(2026, 1, 1)) == date(2026, 1, 29), "earliest next dose")

    # due list
    vaccines = [
        {"vaccine_id": 1, "name": "BCG", "doses_required": 1, "is_routine": True,
         "first_dose_age_days": 0, "recommended_interval_days": 0, "max_start_age_days": 365},
        {"vaccine_id": 2, "name": "Penta", "doses_required": 3, "is_routine": True,
         "first_dose_age_days": 42, "recommended_interval_days": 28, "max_start_age_days": 365},
        {"vaccine_id": 3, "name": "COVID", "doses_required": 2, "is_routine": False,
         "first_dose_age_days": 0, "recommended_interval_days": 28, "max_start_age_days": None},
    ]
    patients = [
        {"patient_id": 1, "first_name": "Old", "last_name": "Baby", "date_of_birth": today - timedelta(days=100)},
        {"patient_id": 2, "first_name": "New", "last_name": "Baby", "date_of_birth": today - timedelta(days=5)},
        {"patient_id": 3, "first_name": "Grown", "last_name": "Up", "date_of_birth": today - timedelta(days=9000)},
        {"patient_id": 4, "first_name": "Soon", "last_name": "Due", "date_of_birth": today - timedelta(days=35)},
    ]
    progress = {(1, 1): (1, today - timedelta(days=100)), (1, 2): (1, today - timedelta(days=58))}
    due = compute_due_list(patients, vaccines, progress, today, soon_days=14)
    by = {(d["patient_id"], d["vaccine"]): d for d in due}
    ok(by[(1, "Penta")]["status"] == "Overdue" and by[(1, "Penta")]["days_overdue"] == 30, "overdue dose 2")
    ok(by[(1, "Penta")]["next_dose"] == 2, "next dose number")
    ok((1, "BCG") not in by, "completed series not listed")
    ok(by[(2, "BCG")]["status"] == "Overdue", "BCG overdue from birth")
    ok((2, "Penta") not in by, "far-future dose hidden")
    ok(by[(4, "Penta")]["status"] == "Due soon", "due within the window")
    ok(all(d["patient_id"] != 3 for d in due), "adults past the start-age limit are not listed")
    ok(all(d["vaccine"] != "COVID" for d in due), "non-routine vaccines are not listed")
    ok(due[0]["status"] == "Overdue", "overdue sorted first")
    ok(any(d["status"] == "Upcoming" for d in compute_due_list(patients, vaccines, progress, today, 14, True)),
       "upcoming doses on request")

    # coverage
    cov = {c["vaccine"]: c for c in compute_coverage(patients, vaccines, progress, today)}
    ok(cov["BCG"]["completed"] == 1 and cov["BCG"]["eligible"] == 3, "BCG coverage counts")
    ok(cov["Penta"]["in_progress"] == 1, "Penta in-progress count")
    ok(0 <= cov["BCG"]["coverage_pct"] <= 100, "coverage is a percentage")

    # CSV import helpers
    ok(parse_date_text("31/03/2024") == date(2024, 3, 31), "day-first date")
    ok(parse_date_text("2024-03-31") == date(2024, 3, 31), "ISO date")
    raises(ValueError, lambda: parse_date_text("31 March"), "bad date")
    ok(parse_gender_text("Female") == "F" and parse_gender_text("x") == "O", "gender words")
    ok(normalise_csv_headers(["First Name", "DOB", "Sex"]) == ["first_name", "date_of_birth", "gender"], "header aliases")
    row = {"first_name": "Ada", "last_name": "Lovelace", "date_of_birth": "1990-12-10", "gender": "f"}
    ok(patient_from_csv_row(row).full_name == "Ada Lovelace", "csv row -> patient")
    raises(ValueError, lambda: patient_from_csv_row({**row, "gender": "?"}), "csv bad gender")
    raises(ValueError, lambda: patient_from_csv_row({**row, "last_name": ""}), "csv missing field")

    # misc
    ok(last_months(3, date(2026, 2, 10)) == ["2025-12", "2026-01", "2026-02"], "month labels cross a year")
    ok(_escape_like("50%_x") == "50\\%\\_x", "LIKE escaping")
    html = build_certificate_html({"patient": {"first_name": "<b>A</b>", "last_name": "B",
        "date_of_birth": date(2020, 1, 1), "gender": "F", "patient_id": 7}, "records": [],
        "org_name": "Org", "code": "IC-TEST", "issued_at": datetime(2026, 1, 1, 12, 0)})
    ok("&lt;b&gt;" in html and "IC-TEST" in html, "certificate escapes HTML")
    ok(friendly_message(Exception("boom")) == "boom", "friendly_message fallback")
    for proc in ("sp_record_vaccination", "sp_void_vaccination", "sp_report_adverse_event",
                 "sp_receive_stock", "sp_adjust_stock", "sp_discard_expired"):
        ok(f"CREATE PROCEDURE {proc}(" in PROCEDURES_V2_SQL, f"stored procedure {proc} is embedded")
    ok([m[0] for m in MIGRATIONS] == [1, 2], "migrations are numbered in order")

    print(f"{checks} self-test checks passed.")
    return 0


# =====================================================================
# 9. COMMAND LINE   python backend.py --help
# =====================================================================
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="backend.py", description=f"{APP_TITLE} {APP_VERSION} - backend tools. "
        "The program itself is started with:  python frontend.py")
    parser.add_argument("--selftest", action="store_true", help="run the built-in tests (no database needed)")
    parser.add_argument("--check", action="store_true", help="connect, create/upgrade the database, report status")
    parser.add_argument("--init-db", action="store_true", help="same as --check (explicit set-up step)")
    parser.add_argument("--print-schema", action="store_true", help="print the full SQL schema to the screen")
    parser.add_argument("--export-sql", metavar="FOLDER", help="write schema.sql and sample_data.sql to FOLDER")
    parser.add_argument("--create-admin", metavar="USERNAME", help="create the first administrator account")
    parser.add_argument("--full-name", default="Administrator", help="full name for --create-admin")
    args = parser.parse_args(argv)

    if args.selftest:
        return selftest()
    full_schema = SCHEMA_V1_SQL.strip() + "\n\n" + PROCEDURES_V2_SQL.strip() + "\n"
    if args.print_schema:
        print(full_schema)
        return 0
    if args.export_sql:
        folder = Path(args.export_sql)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "schema.sql").write_text(full_schema, encoding="utf-8")
        (folder / "stored_procedures.sql").write_text(PROCEDURES_V2_SQL.strip() + "\n", encoding="utf-8")
        (folder / "sample_data.sql").write_text(SAMPLE_DATA_SQL.strip() + "\n", encoding="utf-8")
        print(f"Wrote schema.sql (tables + procedures), stored_procedures.sql and sample_data.sql to {folder}")
        return 0
    if args.check or args.init_db or args.create_admin:
        backend = ImmunoCoreBackend()
        try:
            print(backend.start())
            print(f"Schema version: {backend.schema_version}")
            if args.create_admin:
                import getpass
                password = getpass.getpass("Password for the new administrator: ")
                backend.auth.create_first_admin(args.create_admin, args.full_name, password)
                print(f"Administrator '{args.create_admin}' created.")
        except (ImmunoError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        finally:
            backend.close()
        return 0
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
