"""Synthetic people for the demo. Every name, employer and CV here is invented.

Each persona produces a CV (PDF, or DOCX for one sample) and a hand-checked extraction fixture whose
evidence quotes are verbatim substrings of that CV. `make_samples.py` builds both files."""

SKILLS = [
    # (canonical name, lowercase aliases)
    ("Python", ["py", "python3"]), ("SQL", ["postgresql", "postgres", "mysql"]), ("Go", ["golang"]),
    ("Java", []), ("JavaScript", ["js"]), ("TypeScript", ["ts"]), ("React", ["react.js", "reactjs"]),
    ("Docker", []), ("PyTorch", ["torch"]), ("Machine learning", ["ml"]), ("RLHF", ["reinforcement learning from human feedback"]),
    ("Spark", ["apache spark", "pyspark"]), ("Statistics", ["statistical analysis"]), ("Data engineering", []),
    ("Clinical medicine", ["medicine"]), ("Internal medicine", []), ("Emergency medicine", []), ("Pediatrics", ["paediatrics"]),
    ("Pharmacology", []), ("Medical writing", []),
    ("Financial modelling", ["financial modeling"]), ("Valuation", []), ("IFRS", []), ("Accounting", []), ("Excel", []),
    ("Contract law", []), ("Legal drafting", []), ("Corporate law", ["m&a"]),
    ("Translation", []), ("Japanese", []), ("Linguistics", []), ("Code review", []),
]


def P(key, name, email, headline, country, years, summary, jobs, education, skills, domains, analysis, **extra):
    return dict(key=key, name=name, email=email, headline=headline, country=country, years=years, summary=summary,
                jobs=jobs, education=education, skills=skills, domains=domains, analysis=analysis, **extra)


def A(seniority, strengths, gaps=(), fit=(), flags=()):
    return {"seniority": seniority, "strengths": list(strengths), "gaps": list(gaps), "best_fit_domains": list(fit),
            "flags": [{"kind": k, "detail": d} for k, d in flags]}


PERSONAS = [
    P("maya", "Maya Chen", "maya.chen@example.com", "Machine Learning Engineer", "Canada", 7,
      "Machine learning engineer who builds training and evaluation pipelines for language models.",
      [("Machine Learning Engineer", "Borealis Labs (fictional)", "2022", "present",
        "Built PyTorch training pipelines for transformer models and led an RLHF preference-data programme."),
       ("Data Scientist", "Maplewood Analytics (fictional)", "2019", "2022",
        "Wrote Python services and SQL reporting for retail forecasting.")],
      [("MSc Computer Science", "University of Waterloo", "2018")],
      [("Python", "Wrote Python services"), ("PyTorch", "Built PyTorch training pipelines"), ("RLHF", "led an RLHF preference-data programme"),
       ("SQL", "SQL reporting"), ("Machine learning", "Machine learning engineer who builds training")],
      [("Software engineering", "Machine Learning Engineer"), ("AI training data", "RLHF preference-data programme")],
      A("senior", ["Hands-on LLM training and evaluation", "Python and PyTorch in production"], ["Rate expectation not stated"], ["AI training data", "Software engineering"])),
    P("daniel", "Daniel Okafor", "daniel.okafor@example.com", "Senior Backend Engineer", "Nigeria", 10,
      "Backend engineer focused on reliable APIs and data platforms.",
      [("Senior Backend Engineer", "Lagos Payments Co (fictional)", "2021", "present",
        "Designed Go and Python microservices handling card payments; ran Docker-based deployments."),
       ("Software Engineer", "Delta Systems (fictional)", "2016", "2021", "Maintained PostgreSQL schemas and SQL performance tuning; ran code review for a team of eight.")],
      [("BEng Electrical Engineering", "University of Lagos", "2013")],
      [("Python", "Go and Python microservices"), ("Go", "Designed Go and Python"), ("SQL", "SQL performance tuning"), ("Docker", "Docker-based deployments"), ("Code review", "ran code review")],
      [("Software engineering", "Senior Backend Engineer"), ("Fintech", "handling card payments")],
      A("senior", ["Production backend systems", "Leads code review"], [], ["Software engineering"])),
    P("lucas", "Lucas Silva", "lucas.silva@example.com", "Frontend Engineer", "Brazil", 6,
      "Frontend engineer building accessible React applications.",
      [("Frontend Engineer", "Rio Commerce (fictional)", "2022", "present", "Built React and TypeScript storefronts used by two million customers."),
       ("Web Developer", "Studio Sol (fictional)", "2020", "2022", "Built JavaScript dashboards and some Python tooling.")],
      [("BSc Information Systems", "Universidade de Sao Paulo", "2018")],
      [("React", "Built React and TypeScript"), ("TypeScript", "React and TypeScript storefronts"), ("JavaScript", "Built JavaScript dashboards"), ("Python", "some Python tooling")],
      [("Software engineering", "Frontend engineer")],
      A("mid", ["Strong React/TypeScript"], ["Limited backend experience"], ["Software engineering"])),
    P("tom", "Tom Becker", "tom.becker@example.com", "Data Scientist", "Germany", 4,
      "Data scientist working on forecasting and experimentation.",
      [("Data Scientist", "Rhein Mobility (fictional)", "2022", "present", "Built Python forecasting models and ran statistical analysis of A/B tests in SQL.")],
      [("MSc Statistics", "LMU Munich", "2021")],
      [("Python", "Built Python forecasting models"), ("Statistics", "statistical analysis of A/B tests"), ("SQL", "A/B tests in SQL")],
      [("Data science", "Data scientist working on forecasting")],
      A("mid", ["Experimentation and statistics"], ["No ML-for-language experience stated"], ["Data science"])),
    P("grace", "Grace Mwangi", "grace.mwangi@example.com", "Software Engineer", "Kenya", 3,
      "Software engineer working across Java and Python services.",
      [("Software Engineer", "Savannah Logistics (fictional)", "2023", "present", "Builds Java and Python services for fleet tracking.")],
      [("BSc Computer Science", "University of Nairobi", "2021")],
      [("Java", "Builds Java and Python services"), ("Python", "Java and Python services")],
      [("Software engineering", "Software engineer")],
      A("junior", ["Polyglot backend work"], [], ["Software engineering"])),
    P("ravi", "Ravi Patel", "ravi.patel@example.com", "Junior Python Developer", "India", 2,
      "Junior developer writing Python scripts and automation.",
      [("Python Developer", "Pune Automation (fictional)", "2024", "present", "Writes Python scripts for test automation.")],
      [("BTech Information Technology", "Savitribai Phule Pune University", "2023")],
      [("Python", "Writes Python scripts")], [("Software engineering", "Python Developer")],
      A("junior", ["Test automation"], ["Short work history"], ["Software engineering"])),
    P("priya", "Dr Priya Raman", "priya.raman@example.com", "Consultant Physician, Internal Medicine", "United Kingdom", 12,
      "Consultant physician with an interest in clinical decision support.",
      [("Consultant Physician", "Northgate NHS Trust (fictional)", "2019", "present", "Leads an internal medicine ward and teaches clinical medicine to junior doctors."),
       ("Specialty Registrar", "Westbridge Hospital (fictional)", "2014", "2019", "Rotations in acute and internal medicine; wrote medical writing for trust guidelines.")],
      [("MBBS", "King's College London", "2011"), ("MRCP", "Royal College of Physicians", "2014")],
      [("Clinical medicine", "teaches clinical medicine"), ("Internal medicine", "Leads an internal medicine ward"), ("Medical writing", "wrote medical writing")],
      [("Medicine", "Consultant physician")],
      A("principal", ["Senior clinician", "Teaching experience"], [], ["Medicine"])),
    P("samuel", "Dr Samuel Adeyemi", "samuel.adeyemi@example.com", "Emergency Medicine Physician", "Ireland", 8,
      "Emergency physician interested in triage quality.",
      [("Emergency Physician", "Liffey General Hospital (fictional)", "2018", "present", "Delivers emergency medicine care and clinical medicine audits.")],
      [("MB BCh BAO", "Trinity College Dublin", "2016")],
      [("Emergency medicine", "Delivers emergency medicine care"), ("Clinical medicine", "clinical medicine audits")],
      [("Medicine", "Emergency physician")],
      A("senior", ["Acute care"], [], ["Medicine"])),
    P("hannah", "Dr Hannah Kim", "hannah.kim@example.com", "Pediatrician", "United States", 6,
      "Board-certified pediatrician.",
      [("Pediatrician", "Lakeside Children's Clinic (fictional)", "2020", "present", "Outpatient pediatrics and clinical medicine teaching for residents.")],
      [("MD", "University of Michigan", "2015")],
      [("Pediatrics", "Outpatient pediatrics"), ("Clinical medicine", "clinical medicine teaching")],
      [("Medicine", "Board-certified pediatrician")],
      A("senior", ["Paediatric outpatient care"], [], ["Medicine"])),
    P("sofia", "Sofia Rossi", "sofia.rossi@example.com", "Senior Financial Analyst, CFA", "Italy", 9,
      "CFA charterholder specialising in equity valuation.",
      [("Senior Financial Analyst", "Milano Capital (fictional)", "2020", "present", "Builds financial modelling and valuation for European equities in Excel."),
       ("Analyst", "Banca Verde (fictional)", "2017", "2020", "Credit analysis and IFRS reporting.")],
      [("MSc Finance", "Bocconi University", "2015")],
      [("Financial modelling", "Builds financial modelling"), ("Valuation", "valuation for European equities"), ("Excel", "equities in Excel"), ("IFRS", "IFRS reporting")],
      [("Finance", "CFA charterholder")],
      A("senior", ["Equity valuation", "CFA"], [], ["Finance"])),
    P("james", "James O'Connor", "james.oconnor@example.com", "Corporate Lawyer", "Ireland", 11,
      "Corporate lawyer advising on M&A and commercial contracts.",
      [("Senior Associate", "Harbour & Finch LLP (fictional)", "2015", "present", "Advises on corporate law transactions and contract law disputes; legal drafting of SPAs.")],
      [("LLB", "University College Dublin", "2012")],
      [("Corporate law", "Advises on corporate law"), ("Contract law", "contract law disputes"), ("Legal drafting", "legal drafting of SPAs")],
      [("Law", "Corporate lawyer")],
      A("senior", ["Transactional legal work"], [], ["Law"])),
    P("aisha", "Aisha Bello", "aisha.bello@example.com", "Chartered Accountant", "United Kingdom", 5,
      "Chartered accountant focused on IFRS reporting.",
      [("Senior Accountant", "Thames Audit (fictional)", "2021", "present", "Prepares IFRS financial statements; accounting for revenue and leases.")],
      [("BSc Accounting and Finance", "University of Manchester", "2019")],
      [("IFRS", "Prepares IFRS financial statements"), ("Accounting", "accounting for revenue")],
      [("Finance", "Chartered accountant")],
      A("mid", ["IFRS reporting"], [], ["Finance"])),
    P("mei", "Mei Tanaka", "mei.tanaka@example.com", "Japanese-English Translator", "Japan", 8,
      "Translator and linguist working on technical localisation.",
      [("Senior Translator", "Kyoto Localisation (fictional)", "2018", "present", "Japanese to English translation of technical manuals; linguistics QA for MT output.")],
      [("BA Linguistics", "Kyoto University", "2016")],
      [("Japanese", "Japanese to English"), ("Translation", "English translation of technical manuals"), ("Linguistics", "linguistics QA")],
      [("Languages", "Translator and linguist")],
      A("senior", ["Technical localisation"], [], ["Languages"])),
    P("jon", "Jon Smyth", "jon.smyth@example.com", "Python Developer", "Australia", 5,
      "Python developer building internal tools.",
      [("Python Developer", "Coral Software (fictional)", "2021", "present", "Builds Python APIs and SQL reports for internal tools.")],
      [("BSc Software Engineering", "University of Queensland", "2019")],
      [("Python", "Builds Python APIs"), ("SQL", "SQL reports")],
      [("Software engineering", "Python developer")],
      A("mid", ["Internal tooling"], [], ["Software engineering"])),
    P("carlos", "Carlos Mendez", "carlos.mendez@example.com", "Data Engineer", "Mexico", 6,
      "Data engineer building batch and streaming pipelines.",
      [("Data Engineer", "Aztec Retail (fictional)", "2020", "present", "Builds Spark and Python pipelines over PostgreSQL and S3; data engineering on-call.")],
      [("BSc Computer Engineering", "UNAM", "2018")],
      [("Spark", "Builds Spark and Python"), ("Python", "Spark and Python pipelines"), ("SQL", "over PostgreSQL"), ("Data engineering", "data engineering on-call")],
      [("Software engineering", "Data engineer")],
      A("mid", ["Pipelines at scale"], [], ["Software engineering"])),
    # --- Samples for the live demo upload (not seeded as accounts) ---
    P("alex", "Alex Morgan", "alex.morgan@example.com", "Senior Python Engineer", "United Kingdom", 9,
      "Python engineer who has spent the last three years evaluating code written by language models.",
      [("Senior Python Engineer", "Thamesbyte (fictional)", "2021", "present",
        "Leads code review of Python and SQL services; built an evaluation harness for LLM-generated code using PyTorch models."),
       ("Software Engineer", "Kestrel Data (fictional)", "2017", "2021", "Built Docker-based data services and Go command-line tools.")],
      [("MEng Computing", "Imperial College London", "2015")],
      [("Python", "Leads code review of Python"), ("Code review", "Leads code review"), ("SQL", "Python and SQL services"), ("PyTorch", "using PyTorch models"),
       ("Docker", "Built Docker-based data services"), ("Go", "Go command-line tools")],
      [("Software engineering", "Senior Python Engineer"), ("AI training data", "evaluating code written by language models")],
      A("senior", ["Evaluates LLM-generated code", "Broad Python and SQL depth"], ["Weekly availability not stated"], ["Software engineering", "AI training data"],
        [("date_overlap", "Kestrel Data end year (2021) equals Thamesbyte start year; confirm the handover month")]),
      sample="alex-morgan-cv.pdf"),
    P("elena", "Elena Petrova", "elena.petrova@example.com", "Clinical Pharmacist", "Bulgaria", 7,
      "Clinical pharmacist reviewing medication safety.",
      [("Clinical Pharmacist", "Sofia City Hospital (fictional)", "2019", "present", "Reviews prescriptions for pharmacology interactions and supports clinical medicine teams.")],
      [("MPharm", "Medical University of Sofia", "2017")],
      [("Pharmacology", "pharmacology interactions"), ("Clinical medicine", "supports clinical medicine teams")],
      [("Medicine", "Clinical pharmacist")],
      A("mid", ["Medication safety"], ["Prescribing licence status not stated"], ["Medicine"]),
      sample="elena-petrova-cv.docx", fmt="docx"),
]


# Every CV is dated, so "present" has a fixed meaning: the gold years_experience equals the years covered by the
# employment dates up to this date (the extraction prompt derives years from dates only).
CV_DATE = "December 2026"
REFERENCE_YEAR = 2026


def years_from_dates(jobs) -> int:
    spans = sorted((int(s), REFERENCE_YEAR if e == "present" else int(e)) for _, _, s, e, _ in jobs)
    total, cur = 0, None
    for a, b in spans:
        if cur and a <= cur[1]:
            cur = (cur[0], max(cur[1], b))
        else:
            total += (cur[1] - cur[0]) if cur else 0
            cur = (a, b)
    return total + (cur[1] - cur[0] if cur else 0)


for _p in PERSONAS:
    assert years_from_dates(_p["jobs"]) == _p["years"], f"{_p['key']}: employment dates do not add up to {_p['years']} years"


def cv_text(p: dict) -> str:
    lines = [p["name"], p["headline"], f"{p['email']} | {p['country']}", f"CV updated {CV_DATE}", "", "PROFILE", p["summary"],
             f"{p['years']} years of professional experience.", "", "EXPERIENCE"]
    for title, org, start, end, bullet in p["jobs"]:
        lines += [f"{title}, {org} ({start} - {end})", f"- {bullet}", ""]
    lines.append("EDUCATION")
    lines += [f"{d}, {i}, {y}" for d, i, y in p["education"]]
    lines += ["", "SKILLS", ", ".join(s for s, _ in p["skills"])]
    return "\n".join(lines)


def extraction(p: dict) -> dict:
    return {
        "profile": {
            "headline": p["headline"], "summary": p["summary"], "years_experience": p["years"],
            "skills": [{"name": n, "evidence": e} for n, e in p["skills"]],
            "domains": [{"name": n, "evidence": e} for n, e in p["domains"]],
            "education": [{"degree": d, "institution": i, "year": y} for d, i, y in p["education"]],
            "employment": [{"title": t, "organisation": o, "start": s, "end": e, "summary": b} for t, o, s, e, b in p["jobs"]],
        },
        "analysis": p["analysis"],
    }


def profile_body(p: dict, **extra) -> dict:
    """What the expert confirms after reviewing the prefilled form."""
    body = {
        "full_name": p["name"], "country": p["country"], "headline": p["headline"], "summary": p["summary"],
        "years_experience": p["years"], "weekly_availability_hours": 20, "phone": None,
        "skills": [{"name": n, "evidence": e} for n, e in p["skills"]],
        "domains": [{"name": n, "evidence": e} for n, e in p["domains"]],
        "education": [{"degree": d, "institution": i, "year": y} for d, i, y in p["education"]],
        "employment": [{"title": t, "organisation": o, "start": s, "end": e, "summary": b} for t, o, s, e, b in p["jobs"]],
    }
    body.update(extra)
    return body


BY_KEY = {p["key"]: p for p in PERSONAS}
