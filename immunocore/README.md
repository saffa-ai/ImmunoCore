# ImmunoCore - Immunization Management System

Desktop application (Python, PyQt6, PostgreSQL) for registering patients, recording vaccinations,
tracking vaccine stock and expiry, finding children who are due or overdue, measuring coverage,
printing certificates - with user accounts, roles and a full audit trail.

*(Formerly "VaxTrack".)*

## Quick start
1. Install **Python 3.10+** and **PostgreSQL 12+** (remember the password of the `postgres` user).
2. `pip install -r requirements.txt`
3. Make sure the PostgreSQL service is running, then:
   ```
   python frontend.py
   ```

**You do not need to create a database in pgAdmin.** On start-up the program connects to PostgreSQL,
creates the `immunocore` database if it does not exist, builds every table, view and trigger, and
(first run only) loads sample data. If PostgreSQL asks for a password, a box appears. The first start
then asks you to create the administrator account - there are no default passwords.

Your data lives in PostgreSQL and is there the next time you start. To start over: drop the
`immunocore` database in pgAdmin and run the program again (or set `IMMUNO_SEED_SAMPLE=0` for an empty one).

Optional environment variables (the database password is never saved to disk):
`IMMUNO_DB_HOST`, `IMMUNO_DB_PORT`, `IMMUNO_DB_NAME`, `IMMUNO_DB_USER`, `IMMUNO_DB_PASSWORD`,
`IMMUNO_SEED_SAMPLE=0`, `IMMUNO_HOME` (log/preferences folder, default `~/.immunocore`).

## What is in the box
| Page | What it does |
|---|---|
| Dashboard | KPIs, monthly trend, coverage chart, most overdue children, stock and expiry alerts |
| Patients | Search (name, phone, ID, guardian, district), register/edit, archive, CSV import/export, PDF certificate, history |
| Vaccinations | Record a dose with live schedule guidance, automatic batch (earliest expiry first), void with reason, adverse events |
| Due & Overdue | Worklist of routine doses by status, vaccine and district - jump straight to recording |
| Stock | Levels, batches with expiry, receive / adjust / write off, full movement ledger |
| Reports | Coverage by vaccine and district, monthly activity, by facility/vaccine, adverse events, certificate verification, full export |
| Administration | Facilities, vaccines (schedule rules), health workers, users and roles, settings, audit log |

## Stored procedures (in the database)
Created automatically (schema step 2) and used by the program for every write below. You can also run them in pgAdmin with `CALL`.

| Procedure | Purpose |
|---|---|
| `sp_record_vaccination` | Record a dose; triggers validate order/interval/expiry/stock, pick the batch and reduce stock |
| `sp_void_vaccination` | Void a record with a reason, optionally returning the dose to stock |
| `sp_report_adverse_event` | Report an adverse event on a valid record |
| `sp_receive_stock` | Receive doses into a batch (creates it if new) and write the ledger |
| `sp_adjust_stock` | Stock-take / loss corrections with a mandatory note |
| `sp_discard_expired` | Write off all expired batches (one facility or all) |

Example in pgAdmin: `CALL sp_receive_stock(1, 1, 'LOT-2027-A', CURRENT_DATE + 365, 100, 'Supplier', 'Delivery', NULL::INT);`

Keyboard: Ctrl+N new patient, Ctrl+F find, F5 refresh, Ctrl+L lock, Ctrl+Shift+D light/dark.

## Limits that were removed (compared with VaxTrack 1.x)
| Before | Now |
|---|---|
| Facilities, vaccines and workers could only be added with SQL | Administration screens |
| Gender limited to M/F; health-worker role limited to 4 values | Male / Female / Other; roles are free text |
| Vaccine doses fixed, no boosters; dose box capped at 10 | Per-vaccine "maximum doses" (boosters), recommended vs minimum interval |
| Guardian rule hard-coded at 18 | Setting (0 switches it off) |
| Schedule rules absolute | Switchable in Settings, or overridden by a clinician with a written reason |
| Stock was a single number per vaccine | Batches with expiry, earliest-expiry-first, movement ledger, expiry/low-stock alerts |
| Deleting a record lost it (and never restored stock) | Records are voided with a reason; stock can be returned |
| All patients loaded into memory | Server-side search, thousands of patients are fine |
| Phone numbers had to be plain digits | Spaces, dashes, brackets, leading + accepted |
| One patient at a time | CSV bulk import with a per-line error report |
| Connection details only via code/env | Connection box, remembered host/user (never the password) |
| No login | Users, 5 roles, lock-out, auto-lock, audit trail |

## Rules that stay (and why)
These protect patients' records, so they are **not** switched off by default:
vaccination records cannot be edited or hard-deleted (void them instead); the same dose cannot be
recorded twice; dates cannot be in the future; expired or empty batches cannot be used; archived
patients cannot receive doses; passwords need 8+ characters; at least one administrator must exist.
Dose order / interval and guardian rules *can* be relaxed in Settings if your programme allows it.

## Command-line tools
```
python backend.py --selftest        # 50+ built-in checks, no database needed
python backend.py --check           # connect, create/upgrade the database, report status
python backend.py --export-sql DIR  # write schema.sql and sample_data.sql
python demo_oop.py                  # console demo of the OOP design
```

## Files
```
frontend.py     the PyQt6 application  <-- run this
backend.py      database set-up, domain model, services, rules (everything else)
database/       the same SQL as separate files - optional: schema.sql (tables + procedures), stored_procedures.sql, sample_data.sql
docs/ARCHITECTURE.md   ER diagram, business rules, roles, security notes
demo_oop.py     console demo of the OOP concepts
```

## Notes
* The sample vaccine schedule is **illustrative**. Check it against your national immunization schedule
  (Administration > Vaccines) before using the program with real patients.
* Back up with PostgreSQL: `pg_dump -U postgres -F c -f immunocore_backup.dump immunocore`.
* The log file is `~/.immunocore/immunocore.log` - send it along when reporting a problem.
