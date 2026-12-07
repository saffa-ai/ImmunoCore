# ImmunoCore - architecture notes

## Two files, three layers
```
frontend.py   PyQt6 screens (presentation)          <- you run this
backend.py    services + domain model + database    <- imported by the frontend
PostgreSQL    tables, views, triggers (rules that every client must obey)
```
`backend.py` also works on its own: `python backend.py --help`
(`--selftest`, `--check`, `--print-schema`, `--export-sql`, `--create-admin`).

## Entity-relationship diagram
```mermaid
erDiagram
    facility ||--o{ health_worker : employs
    facility ||--o{ stock_batch : holds
    facility ||--o{ app_user : "home of"
    facility ||--o{ patient : "registered at"
    vaccine  ||--o{ stock_batch : "lots of"
    patient  ||--o{ vaccination_record : receives
    vaccine  ||--o{ vaccination_record : given
    health_worker ||--o{ vaccination_record : administers
    stock_batch ||--o{ vaccination_record : "dose taken from"
    stock_batch ||--o{ stock_movement : ledger
    vaccination_record ||--o{ adverse_event : "may cause"
    patient  ||--o{ certificate : issued
    app_user ||--o{ audit_log : "acts in"
```
Other tables: `app_setting` (rules you can change), `schema_version` (migrations).
Views: `v_vaccination_history`, `v_patient_progress`, `v_stock_levels`, `v_batch_overview`.

## Rules enforced by the database (triggers)
| Rule | Where | Configurable |
|---|---|---|
| Guardian required below an age | `trg_patient_validate` | setting `guardian_required_under_age` (0 = off) |
| Dose number <= vaccine's max doses (boosters allowed) | `trg_record_before_insert` | per vaccine |
| Previous dose must exist and minimum interval respected | same | setting `enforce_schedule`; a clinician can override with a written reason |
| No duplicate valid dose for the same patient/vaccine/dose number | same + partial unique index | - |
| Batch must match vaccine + facility, not be expired, not be empty | same | - |
| No stock = no dose (earliest-expiry batch is used automatically) | same | setting `allow_without_stock` |
| Stock reduced and written to the ledger in the same transaction | same | - |
| Vaccination records are never edited or deleted - they are voided with a reason | `trg_record_before_update`, `trg_record_block_delete` | - |
| Voiding can return the dose to stock | `trg_record_before_update` | chosen per void |
| Every change to key tables is audited with the signed-in user | `trg_audit` | - |

## Stored procedures
`sp_record_vaccination`, `sp_void_vaccination`, `sp_report_adverse_event`, `sp_receive_stock`, `sp_adjust_stock`,
`sp_discard_expired` (migration 2). Each runs in one transaction with the triggers above; the application calls them
with `CALL` and reads the new id from the INOUT parameter. Source: `database/stored_procedures.sql`.

## Roles
| Permission | Admin | Clinician | Vaccinator | Clerk | Viewer |
|---|:-:|:-:|:-:|:-:|:-:|
| View patients, history, stock, reports | x | x | x | x | x |
| Register / edit patients | x | x | x | x | |
| Archive / restore patients | x | x | | x | |
| Import patients (CSV) | x | x | | x | |
| Record vaccinations, report adverse events | x | x | x | | |
| Void a vaccination | x | x | | | |
| Override schedule rules (with reason) | x | x | | | |
| Receive / adjust / write off stock | x | x | | | |
| Print certificates, export CSV | x | x | x | x | |
| Facilities, vaccines, workers | x | | | | |
| Users, settings, audit log, full export | x | | | | |

## Security notes
* Passwords: salted scrypt hashes (PBKDF2 fallback); 8+ characters with a letter and a number.
* 5 failed sign-ins lock an account for 15 minutes; an administrator can unlock it.
* No default account exists - the first start asks you to create the administrator.
* The screen locks after a configurable idle time (default 15 minutes).
* All SQL uses bound parameters. The database password is never written to disk.
* Application log: `~/.immunocore/immunocore.log` (override with `IMMUNO_HOME`).

## Adding a database upgrade later
Append `(2, "description", SQL)` to `MIGRATIONS` in `backend.py`. Existing installations apply it
automatically, once, in order, inside a transaction.
