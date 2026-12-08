"""Reviewed dates from Newark's adopted 2027 Municipal Council schedule."""

RESOLUTION_URL = (
    "https://newark.legistar.com/LegislationDetail.aspx?"
    "ID=8327201&GUID=D52D2652-E7E7-45CB-AEB8-4BC55E78E9F4"
)
START_RULES_URL = (
    "https://www.newarknj.gov/DocumentCenter/View/882/Municipal-Council-Rules-PDF"
)

# Resolution 26-1627, section 2, supplies the dates and meeting types.
# A listed time is a standard local start from Council Rules II–IV. Dates
# outside the usual pattern await a meeting-specific notice for their time.
# November 23 has two distinct entries in the resolution.
DATES = (
    ("2027-01-05", "pre", "10:00"),
    ("2027-01-06", "regular", "12:30"),
    ("2027-01-12", "special", "10:00"),
    ("2027-01-19", "pre", "10:00"),
    ("2027-01-20", "regular", "18:30"),
    ("2027-02-02", "pre", "10:00"),
    ("2027-02-03", "regular", "12:30"),
    ("2027-02-16", "pre", "10:00"),
    ("2027-02-17", "regular", "18:30"),
    ("2027-02-23", "special", "10:00"),
    ("2027-03-02", "pre", "10:00"),
    ("2027-03-03", "regular", "12:30"),
    ("2027-03-16", "pre", "10:00"),
    ("2027-03-17", "regular", "18:30"),
    ("2027-03-23", "special", "10:00"),
    ("2027-04-06", "pre", "10:00"),
    ("2027-04-07", "regular", "12:30"),
    ("2027-04-20", "pre", "10:00"),
    ("2027-04-21", "regular", "18:30"),
    ("2027-04-27", "special", "10:00"),
    ("2027-05-04", "pre", "10:00"),
    ("2027-05-05", "regular", "12:30"),
    ("2027-05-18", "pre", "10:00"),
    ("2027-05-19", "regular", "18:30"),
    ("2027-06-15", "pre", "10:00"),
    ("2027-06-16", "regular", None),
    ("2027-07-13", "pre", "10:00"),
    ("2027-07-14", "regular", None),
    ("2027-08-03", "pre", "10:00"),
    ("2027-08-04", "regular", None),
    ("2027-09-07", "pre", "10:00"),
    ("2027-09-08", "regular", None),
    ("2027-09-14", "special", "10:00"),
    ("2027-09-21", "pre", "10:00"),
    ("2027-09-22", "regular", None),
    ("2027-10-05", "pre", "10:00"),
    ("2027-10-06", "regular", "12:30"),
    ("2027-10-12", "special", "10:00"),
    ("2027-10-19", "pre", "10:00"),
    ("2027-10-20", "regular", "18:30"),
    ("2027-11-03", "pre", "10:00"),
    ("2027-11-04", "regular", None),
    ("2027-11-23", "pre", None),
    ("2027-11-23", "regular", None),
    ("2027-11-30", "pre", "10:00"),
    ("2027-12-01", "regular", "12:30"),
    ("2027-12-07", "special", None),
    ("2027-12-14", "pre", "10:00"),
    ("2027-12-15", "regular", "18:30"),
)
