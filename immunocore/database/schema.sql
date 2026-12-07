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
