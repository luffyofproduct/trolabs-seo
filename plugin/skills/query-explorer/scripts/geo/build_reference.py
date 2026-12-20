# /// script
# requires-python = ">=3.10"
# dependencies = ["openpyxl"]
# ///
"""Build geo/us_places.csv.gz — the reference table `qe.py geo` matches against.

    uv run geo/build_reference.py /path/to/ref

One-time job; the output is committed. Rebuild only when the sources are
refreshed. The ref folder must hold:

    uscities*.csv          SimpleMaps US Cities: names, county FIPS, lat/lng
    sub-est2024.csv        Census place population estimates (July 2024)
    cbsa-est2024.csv       Census metro/micro area and county population estimates
    cbsa_delineation.xlsx  Census/OMB July 2023 delineation: county -> metro area

Output, one row per place (kind=city) and per county (kind=county):
    kind, name, state, county_fips, county, cbsa_code, cbsa_title, cbsa_type,
    population, metro_population, lat, lng
"""

import csv
import gzip
import re
import sys
from pathlib import Path

import openpyxl

ref = Path(sys.argv[1])
out = Path(__file__).resolve().parent / "us_places.csv.gz"

STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC",
    "Florida": "FL", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL",
    "Indiana": "IN", "Iowa": "IA", "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA",
    "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN",
    "Mississippi": "MS", "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
    "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
    "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR",
    "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA",
    "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY",
}

# Census population: incorporated places (162) and, where no place has the name,
# county subdivisions (061: New England towns, townships). Larger wins a name clash.
place_pop = {}
with open(ref / "sub-est2024.csv", encoding="latin-1", newline="") as f:
    for r in csv.DictReader(f):
        if r["SUMLEV"] not in ("162", "061") or r["STNAME"] not in STATES:
            continue
        name = re.sub(r" (city|town|village|borough|municipality|township|CDP)$", "", r["NAME"])
        if name.startswith("Balance of"):
            continue
        key = (name.lower(), STATES[r["STNAME"]])
        try:
            pop = int(r["POPESTIMATE2024"])
        except ValueError:
            continue
        rank = (r["SUMLEV"] == "162", pop)
        if key not in place_pop or rank > place_pop[key][0]:
            place_pop[key] = (rank, pop)

cbsa_pop, county_pop = {}, {}
with open(ref / "cbsa-est2024.csv", encoding="latin-1", newline="") as f:
    for r in csv.DictReader(f):
        try:
            pop = int(r["POPESTIMATE2024"])
        except ValueError:
            continue
        if r["STCOU"]:
            county_pop[r["STCOU"]] = pop
        elif not r["MDIV"]:               # whole CBSAs only, not metropolitan divisions
            cbsa_pop[r["CBSA"]] = pop

rows = list(openpyxl.load_workbook(ref / "cbsa_delineation.xlsx", read_only=True).active.iter_rows(values_only=True))
h = next(i for i, r in enumerate(rows) if str(r[0]).strip() == "CBSA Code")
col = {str(name): i for i, name in enumerate(rows[h])}
county_cbsa = {}
for r in rows[h + 1:]:
    if r[col["CBSA Code"]] is None or r[col["FIPS State Code"]] is None:
        continue
    fips = str(r[col["FIPS State Code"]]).zfill(2) + str(r[col["FIPS County Code"]]).zfill(3)
    county_cbsa[fips] = (str(r[col["CBSA Code"]]), r[col["CBSA Title"]],
                         r[col["Metropolitan/Micropolitan Statistical Area"]])

records, counties = [], {}
gaz = next(ref.glob("uscities*.csv"))
with open(gaz, encoding="utf-8-sig", newline="") as f:
    for r in csv.DictReader(f):
        st = r["state_id"]
        if st not in STATES.values():
            continue
        fips = r["county_fips"].zfill(5)
        code, title, kind = county_cbsa.get(fips, ("", "", ""))
        census = place_pop.get((r["city_ascii"].lower(), st))
        pop = census[1] if census else (int(float(r["population"])) if r["population"] else "")
        records.append(["city", r["city_ascii"], st, fips, r["county_name"], code, title, kind,
                        pop, cbsa_pop.get(code, ""), r["lat"], r["lng"]])
        counties[fips] = [r["county_name"], st, code, title, kind]
for fips, (name, st, code, title, kind) in sorted(counties.items()):
    records.append(["county", name, st, fips, name, code, title, kind,
                    county_pop.get(fips, ""), cbsa_pop.get(code, ""), "", ""])

with gzip.open(out, "wt", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["kind", "name", "state", "county_fips", "county", "cbsa_code", "cbsa_title",
                "cbsa_type", "population", "metro_population", "lat", "lng"])
    w.writerows(records)
n_city = sum(1 for r in records if r[0] == "city")
print(f"{n_city} places ({sum(1 for r in records if r[0] == 'city' and r[8] != '')} with population), "
      f"{len(records) - n_city} counties -> {out.name}")
