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
