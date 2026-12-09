"""Writes the dbt_gea sample project: synthetic GEA safety data (bronze seeds) shaped like four tables of the GEA
standards DDL (gea_standards_ddl.sql), and the silver models that clean and type them. Synthetic: every name, number
and person is made up. Repeatable: the same seed gives the same files.

  brz_gea_org_units      org_unit_mapping      GEA divisions and their plants (the hierarchy)
  brz_gea_incidents      incident_data         5,000 safety events, Jan 2025 to Nov 2026
  brz_gea_working_hours  working_hour_data     hours worked and lost days per plant per month
  brz_gea_measures       measure_data          corrective actions: open or closed, priority, responsible plant

Run: python3 sample_data/generate_gea.py   (writes sample_data/dbt_gea/)
"""

import csv
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

random.seed(20261206)
OUT = Path(__file__).parent / "dbt_gea"
MONTHS = [date(2025 + (m // 12), m % 12 + 1, 1) for m in range(23)]           # Jan 2025 .. Nov 2026
DIVISIONS = ["Separation & Flow Technologies", "Liquid & Powder Technologies", "Food & Healthcare Technologies",
             "Farm Technologies", "Heating & Refrigeration Technologies"]
PLANTS = [  # (division index, plant, country, employees)
    (0, "Oelde Plant", "DEU", 1400), (0, "Kolding Plant", "DNK", 520), (0, "Tilburg Plant", "NLD", 380),
    (0, "Pune Plant", "IND", 640), (0, "Naperville Plant", "USA", 300),
    (1, "Düsseldorf Plant", "DEU", 900), (1, "Skanderborg Plant", "DNK", 450), (1, "Bologna Plant", "ITA", 410),
    (1, "Jiangyin Plant", "CHN", 760), (1, "Galesburg Plant", "USA", 280),
    (2, "Ahaus Plant", "DEU", 610), (2, "Lyon Plant", "FRA", 330), (2, "Alcobendas Plant", "ESP", 260),
    (2, "Bakel Plant", "NLD", 350), (2, "Wallau Plant", "DEU", 240),
    (3, "Bönen Plant", "DEU", 690), (3, "Château-Thierry Plant", "FRA", 300), (3, "Kansas City Plant", "USA", 330),
    (3, "Kraków Plant", "POL", 420), (3, "Hamilton Plant", "CAN", 190),
    (4, "Hildesheim Plant", "DEU", 560), (4, "Berlin Plant", "DEU", 470), (4, "Lublin Plant", "POL", 520),
    (4, "Monterrey Plant", "MEX", 380), (4, "Mumbai Plant", "IND", 450),
]
TYPES = [  # (observation type, group, weight, injury?, typical cost)
    ("Near miss", "Near miss & observation", 45, False, 0), ("Unsafe condition", "Near miss & observation", 20, False, 0),
    ("First aid", "Injury", 15, True, 150), ("Medical treatment", "Injury", 8, True, 2500),
    ("Lost time injury", "Injury", 6, True, 18000), ("Property damage", "Damage", 6, False, 6000),
]
PEOPLE = ["Employee"] * 70 + ["Temporary worker"] * 12 + ["Contractor"] * 14 + ["Visitor"] * 4
FIRST = ["Anna", "Lukas", "Mia", "Jonas", "Sofia", "Mateo", "Priya", "Chen", "Olivia", "Noah", "Elif", "Kenji"]
LAST = ["Schmidt", "Jensen", "de Vries", "Kumar", "Rossi", "Nowak", "Martin", "Garcia", "Li", "Brown", "Yilmaz"]
ACTIONS = ["Replace worn guard on {m}", "Retrain team on lockout/tagout", "Mark walkway near {m}", "Fix lighting in {m} area",
           "Update risk assessment for {m}", "Install anti-slip flooring", "Review PPE for {m} work", "Repair leak at {m}"]
MACHINES = ["separator line", "homogenizer", "spray dryer", "packing line", "compressor room", "loading bay"]

today = date(2026, 12, 6)


def write(name: str, header: list[str], rows: list[list]) -> None:
    path = OUT / "seeds" / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as file:
        out = csv.writer(file)
        out.writerow(header)
        out.writerows(rows)
    print(f"{name}: {len(rows)} rows")


# --- org_unit_mapping: GEA (1) → divisions (2..6) → plants (lft/rgt nested set) ---------------------------------
units, lft = [], 1
gea_row = [1, "GEA Group (sample)", "", 0, 0, 1]
units.append(gea_row)
plant_ids = {}
for d, division in enumerate(DIVISIONS):
    division_id = 10 + d
    start = lft = lft + 1
    plants = [p for p in PLANTS if p[0] == d]
    for i, (_, plant, country, employees) in enumerate(plants):
        plant_id = 100 + d * 10 + i
        plant_ids[plant] = (plant_id, division, country, employees)
        units.append([plant_id, plant, division_id, lft + 1, lft + 2, 3])
        lft += 2
    lft += 1
    units.append([division_id, division, 1, start, lft, 2])
gea_row[3], gea_row[4] = 1, lft + 1
write("brz_gea_org_units", ["id", "name", "parent_org_id", "lft", "rgt", "level"], sorted(units))

# --- incident_data: 5,000 events, more at bigger plants ----------------------------------------------------------
weights = [employees for (_, _, _, employees) in plant_ids.values()]
names = list(plant_ids)
type_weights = [t[2] for t in TYPES]
incidents, injuries, lost_days = [], defaultdict(int), defaultdict(float)
for n in range(5000):
    plant = random.choices(names, weights)[0]
    plant_id, division, country, _ = plant_ids[plant]
    month = random.choice(MONTHS)
    when = datetime(month.year, month.month, random.randint(1, 28), random.randint(5, 22), random.randint(0, 59))
    kind, group, _, injury, cost = random.choices(TYPES, type_weights)[0]
    person = random.choice(PEOPLE)
    age_days = (today - when.date()).days
    closed = 1 if random.random() < (0.95 if age_days > 120 else 0.55) else 0
    if injury:
        injuries[(plant_id, month)] += 1
    if kind == "Lost time injury":
        lost_days[(plant_id, month)] += random.randint(1, 30)
    shown_kind = kind.upper() if random.random() < 0.02 else (f" {kind}" if random.random() < 0.02 else kind)
    incidents.append([
        200000 + n, closed, f"{max(0, random.gauss(cost, cost * 0.4)):.2f}" if cost and random.random() > 0.03 else "",
        1 if injury or kind == "Property damage" else 0, TYPES.index(next(t for t in TYPES if t[0] == kind)) + 1,
        shown_kind, ["Near miss & observation", "Injury", "Damage"].index(group) + 1, group, plant_id, plant, 3,
        "GEA Group (sample)", division, when.strftime("%Y-%m-%d %H:%M:%S"), "Europe/Berlin", when.strftime("%Y-%m"),
        f"FY{when.year}", (when.month - 1) // 3 + 1, country, random.randint(10000, 19999), person,
        f"{random.choice(FIRST)} {random.choice(LAST)}" if person in ("Contractor", "Visitor") else ""])
incidents.sort(key=lambda r: r[13])
write("brz_gea_incidents",
      ["id", "is_closed", "cost", "event_with_consequences", "observation_type_id", "observation_type",
       "observation_type_group_id", "observation_type_group", "organisational_unit_id", "event_orgname",
       "se_org_level", "org_level_1_name", "org_level_2_name", "datetime_of_incident", "datetime_of_incident_tz",
       "accident_month", "fiscal_year", "fiscal_quarter", "country_code", "created_by_id", "concerned_person_type",
       "external_name"], incidents)

# --- working_hour_data: per plant per month, consistent with the incidents above ---------------------------------
hours = []
for plant, (plant_id, division, _, employees) in plant_ids.items():
    for month in MONTHS:
        staff = round(employees * random.uniform(0.97, 1.03))
        own = staff * random.uniform(138, 152)
        hours.append(["GEA Group (sample)", division, 3, plant_id, plant, month.isoformat(), f"{staff:.2f}",
                      f"{own:.2f}", f"{own * random.uniform(0.04, 0.12):.2f}", f"{own * random.uniform(0.03, 0.09):.2f}",
                      injuries[(plant_id, month)], f"{lost_days[(plant_id, month)]:.2f}"])
write("brz_gea_working_hours",
      ["org_level_1_name", "org_level_2_name", "level", "organisational_unit_id", "organisational_unit_name",
       "time_of_accident", "amount_employee", "amount_wh_own_staff", "amount_wh_temporary_worker",
       "amount_wh_external_person", "event_count", "loss_day_count"], hours)

# --- measure_data: corrective actions --------------------------------------------------------------------------
measures = []
for n in range(2500):
    plant = random.choices(names, weights)[0]
    plant_id = plant_ids[plant][0]
    created = datetime(2025, 1, 1) + timedelta(days=random.randint(0, (today - date(2025, 1, 1)).days - 1),
                                               hours=random.randint(7, 17))
    age = (today - created.date()).days
    measures.append([500000 + n, random.choice(ACTIONS).format(m=random.choice(MACHINES)), f"M-{n + 1:05d}",
                     random.choices([1, 2, 3], [20, 50, 30])[0], 1 if random.random() < 0.15 else 0,
                     1 if random.random() < (0.9 if age > 90 else 0.4) else 0, plant_id,
                     random.choice([plant_id, plant_id, random.choice(list(plant_ids.values()))[0]]),
                     random.choices(["Incident", "Audit", "Inspection"], [50, 30, 20])[0], "en",
                     created.strftime("%Y-%m-%d %H:%M:%S")])
write("brz_gea_measures",
      ["measure_id", "need_for_action", "serial_number", "priority_id", "is_central_relevant", "is_closed",
       "responsible_organisational_unit_id", "creator_organisational_unit_id", "context", "locale_code",
       "created_on"], measures)
