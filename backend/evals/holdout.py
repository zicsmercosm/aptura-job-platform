"""Holdout CVs for the extraction eval: five fictional people, one per domain, written after prompt cv-v3 was tuned
and never used to tune it. They are not seeded and have no fixture, so they only score against a live model.

    python -m evals.cv_extraction --holdout
"""
from seed.personas import A, P, years_from_dates

HOLDOUT = [
    P("ho-software", "Tomasz Wilk", "tomasz.wilk@example.com", "Frontend Engineer", "Poland", 7,
      "Frontend engineer building accessible web applications in TypeScript.",
      [("Frontend Engineer", "Vistula Software (fictional)", "2022", "present",
        "Built React and TypeScript dashboards and ran accessibility testing with screen readers."),
       ("Web Developer", "Krakow Digital (fictional)", "2019", "2022", "Wrote Node.js APIs and end-to-end tests with Playwright.")],
      [("BSc Computer Science", "AGH University of Krakow", "2019")],
      [("TypeScript", "Built React and TypeScript dashboards"), ("React", "Built React and TypeScript"),
       ("Node.js", "Wrote Node.js APIs"), ("Accessibility testing", "ran accessibility testing"), ("Playwright", "end-to-end tests with Playwright")],
      [("Software engineering", "Frontend engineer building accessible web applications")],
      A("mid", ["Accessible TypeScript front ends"], [], ["Software engineering"])),
    P("ho-fpa", "Amara Nwosu", "amara.nwosu@example.com", "FP&A Manager", "United Kingdom", 10,
      "Finance professional leading budgeting, forecasting and variance analysis for multi-site businesses.",
      [("FP&A Manager", "Thames Retail Group (fictional)", "2021", "present",
        "Owned the annual budget and monthly variance analysis; built the three-statement financial model."),
       ("Financial Analyst", "Northgate Logistics (fictional)", "2016", "2021", "Prepared rolling forecasts and management reporting in Excel.")],
      [("BSc Accounting and Finance", "University of Leeds", "2015"), ("ACCA", "Association of Chartered Certified Accountants", "2019")],
      [("Financial modelling", "built the three-statement financial model"), ("Variance analysis", "monthly variance analysis"),
       ("Budgeting", "Owned the annual budget"), ("Forecasting", "Prepared rolling forecasts"), ("Excel", "management reporting in Excel")],
      [("Finance", "Finance professional leading budgeting")],
      A("senior", ["Budgeting and forecasting ownership"], [], ["Finance"])),
    P("ho-health", "Lina Haddad", "lina.haddad@example.com", "Clinical Pharmacist", "Jordan", 8,
      "Clinical pharmacist specialising in medication review for older adults.",
      [("Clinical Pharmacist", "Amman General Hospital (fictional)", "2020", "present",
        "Led medication review for geriatric wards and wrote prescribing guidance based on clinical guidelines."),
       ("Hospital Pharmacist", "Zarqa Medical Centre (fictional)", "2018", "2020", "Checked prescriptions and advised doctors on drug interactions.")],
      [("PharmD", "University of Jordan", "2017")],
      [("Pharmacology", "advised doctors on drug interactions"), ("Medication review", "Led medication review"),
       ("Clinical guidelines", "prescribing guidance based on clinical guidelines")],
      [("Healthcare", "Clinical pharmacist specialising in medication review"), ("Pharmacy", "Hospital Pharmacist")],
      A("senior", ["Geriatric medication review"], [], ["Healthcare"])),
    P("ho-design", "Felix Moreau", "felix.moreau@example.com", "Presentation Designer", "France", 5,
      "Presentation designer turning complex data into clear executive slide decks.",
      [("Presentation Designer", "Lumiere Consulting (fictional)", "2023", "present",
        "Designed executive PowerPoint decks and data visualisation for board meetings."),
       ("Graphic Designer", "Atelier Nord (fictional)", "2021", "2023", "Created brand templates in Figma and storyboards for pitch narratives.")],
      [("BA Graphic Design", "ECV Paris", "2020")],
      [("PowerPoint", "Designed executive PowerPoint decks"), ("Data visualisation", "data visualisation for board meetings"),
       ("Figma", "brand templates in Figma"), ("Storytelling", "storyboards for pitch narratives")],
      [("Design", "Presentation designer")],
      A("mid", ["Executive slide design"], [], ["Design"])),
    P("ho-legal", "Rhea Kapoor", "rhea.kapoor@example.com", "Commercial Lawyer", "India", 12,
      "Commercial lawyer advising technology companies on contracts and transactions.",
      [("Senior Associate", "Kapoor and Rao LLP (fictional)", "2019", "present",
        "Led contract drafting for SaaS agreements and due diligence on technology acquisitions."),
       ("Associate", "Mumbai Legal Partners (fictional)", "2014", "2019", "Carried out legal research on Indian contract law and data protection.")],
      [("LLB", "National Law School of India University", "2014")],
      [("Contract drafting", "Led contract drafting for SaaS agreements"), ("Due diligence", "due diligence on technology acquisitions"),
       ("Legal research", "legal research on Indian contract law"), ("Data protection", "contract law and data protection")],
      [("Law", "Commercial lawyer advising technology companies")],
      A("senior", ["Technology contracts"], [], ["Law"])),
]

for _p in HOLDOUT:  # the same check the seeded personas get: gold years must follow from the employment dates
    assert years_from_dates(_p["jobs"]) == _p["years"], f"{_p['key']}: employment dates do not add up to {_p['years']} years"
