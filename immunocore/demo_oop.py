"""Console demo of the object-oriented design behind ImmunoCore (no database needed).

Run:  python demo_oop.py
Shows: abstraction (Person is an ABC), encapsulation (validating properties),
inheritance (single, hierarchical, multiple), polymorphism, class/static methods.
"""
from datetime import date, timedelta

from backend import (ChildPatient, HealthWorker, Patient, Person, UserAccount, Vaccine,
                     VaccinationRecord)

today = date.today()

print("1. Abstraction - Person cannot be created directly")
try:
    Person("A", "B")
except TypeError as exc:
    print("   TypeError:", exc)

print("\n2. Encapsulation - setters validate every change")
adult = Patient("Ibrahim", "Conteh", date(1990, 5, 1), "M", phone="+232 76 123 456")
for bad in ("abc", "123"):
    try:
        adult.phone = bad
    except ValueError as exc:
        print(f"   phone={bad!r} rejected: {exc}")

print("\n3. Factory (class method) + inheritance + polymorphism")
child = Patient.build(first_name="Aisha", last_name="Koroma", date_of_birth=today - timedelta(days=120),
                      gender="F", guardian_name="Hawa Koroma")
nurse = HealthWorker("Aminata", "Kamara", "Nurse", facility_id=1)
admin = UserAccount("Ada", "Admin", "ada", "Admin")
for person in (adult, child, nurse, admin):                # same call, different behaviour
    print("  ", type(person).__name__.ljust(13), "->", person.printable())
print("   child is a ChildPatient:", isinstance(child, ChildPatient), "| is a Patient:", isinstance(child, Patient))

print("\n4. A guardian is required below the configured age")
try:
    Patient.build(first_name="Baby", last_name="X", date_of_birth=today - timedelta(days=30), gender="M")
except ValueError as exc:
    print("   ValueError:", exc)

print("\n5. Vaccines know their schedule")
penta = Vaccine("Pentavalent", 3, min_interval_days=28, recommended_interval_days=28, max_doses=3)
print("   next recommended dose after", today, "->", penta.next_dose_due(today))
record = VaccinationRecord(child, penta, nurse, 1)
print("  ", record)
try:
    VaccinationRecord(child, penta, nurse, 4)
except ValueError as exc:
    print("   ValueError:", exc)

print("\n6. Role-based permissions")
print("   Admin can manage users:", admin.can("admin.users"))
print("   Viewer can edit patients:", UserAccount("V", "W", "vw", "Viewer").can("patients.edit"))
print("\nPeople objects created in this demo:", Person.people_created())
