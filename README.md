# ImmunoCore

## Immunization Management System

ImmunoCore is a desktop application that helps clinics manage patient immunization records and vaccine inventory. Staff can register patients, record vaccinations, monitor stock, review due doses, and generate reports through one application.

## What the system does

- Registers and manages patient information
- Records vaccination doses and maintains patient vaccination history
- Tracks vaccine batches, quantities, expiry dates, and stock movements
- Identifies patients with doses due or overdue
- Supports user accounts, roles, and permission checks
- Produces coverage, activity, stock, and other operational reports
- Keeps an audit trail of important database changes

## How it is organized

ImmunoCore is built from three cooperating parts:

| Part | File or location | Responsibility |
|---|---|---|
| Frontend | `frontend.py` | PyQt6 screens, forms, tables, charts, and user interactions |
| Backend | `backend.py` | Application logic, domain objects, authentication, services, and database access |
| Database | `database/schema.sql`, `database/stored_procedures.sql` | PostgreSQL tables, relationships, data constraints, procedures, and database rules |

The frontend sends requests to backend services. The backend checks permissions and coordinates operations with PostgreSQL. The database stores the records and enforces important integrity rules.

## Object-oriented design

The code uses classes to organize screens and application concepts. Examples include:

- `Page`, `PatientsPage`, and `VaccinationsPage` for the interface
- `Person`, `Patient`, `HealthWorker`, `Vaccine`, and `VaccinationRecord` for domain concepts
- `PatientRepository`, `VaccinationService`, and `StockService` for application operations

Inheritance allows specialized classes to reuse shared behavior. For example, `Patient` extends `Person`, and feature-specific pages extend the shared `Page` class. Encapsulation is shown in model properties that validate values before storing them, such as patient date of birth and gender.

## Example workflow: recording a vaccination

1. A staff member enters vaccination details in the interface.
2. The frontend passes the request to the backend.
3. The backend checks whether the signed-in user has permission.
4. The backend calls the database procedure for recording the dose.
5. PostgreSQL checks the applicable rules and stores the vaccination record. Stock can also be updated as part of the operation.
6. The backend returns the result to the application.

## Database overview

The PostgreSQL schema stores related information in tables such as `patient`, `vaccine`, `health_worker`, `vaccination_record`, `stock_batch`, and `stock_movement`. Primary and foreign keys connect the records. Constraints, indexes, procedures, and triggers help protect data consistency and support common queries.

The architecture guide describes the relationships and database rules. The SQL files contain their implementation.

## Documentation

- `README.md` — project overview, setup, configuration, and features
- `docs/ARCHITECTURE.md` — application layers, entity relationships, database rules, roles, and security notes
- `database/schema.sql` — PostgreSQL schema
- `database/stored_procedures.sql` — database procedures for key operations
- `demo_oop.py` — OOP demonstration

## Technology

- Python
- PyQt6
- PostgreSQL

For installation requirements and startup steps, consult the project's existing `README.md` and `requirements.txt`.

## Project purpose

ImmunoCore brings the user interface, application logic, and database together to support organized immunization work. Its object-oriented structure helps keep screens and business responsibilities manageable, while PostgreSQL stores connected records and applies database-level rules.
