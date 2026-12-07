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
