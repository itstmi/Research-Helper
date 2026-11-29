"""Made-up papers and authors for sandbox mode. No real person is ever emailed.

Every address uses example.org, a domain reserved for documentation.
Each corresponding author follows one scenario so the demo shows every
kind of reply the agents must handle. Paper 9 has public data and paper 10 offers none,
so the demo also shows the papers that need no email.
"""

PAPERS = [
    {
        "doi": "10.5555/sandbox.001",
        "title": "Vitamin D supplementation and sputum conversion in pulmonary tuberculosis: a randomised trial in Lahore",
        "journal": "Sandbox Journal of Respiratory Medicine",
        "year": 2025,
        "statement": "The datasets used and analysed during the current study are available from the corresponding author on reasonable request.",
        "authors": [
            {"name": "Ayesha Rahman", "email": "ayesha.rahman@example.org", "corresponding": True, "scenario": "yes"},
            {"name": "Imran Qureshi", "email": "imran.qureshi@example.org", "corresponding": False, "scenario": "yes"},
        ],
        "reported": {"participants": 120, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.002",
        "title": "Zinc as adjunct therapy for childhood pneumonia in rural Sindh",
        "journal": "Sandbox Paediatrics",
        "year": 2024,
        "statement": "Data are available upon request.",
        "authors": [
            {"name": "Bilal Ahmed", "email": "bilal.ahmed@example.org", "corresponding": True, "scenario": "partial"},
        ],
        "reported": {"participants": 200, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.003",
        "title": "Metformin and glycaemic control in South Asian adults with prediabetes",
        "journal": "Sandbox Diabetes Research",
        "year": 2023,
        "statement": "Individual participant data may be shared upon reasonable request to the corresponding author, subject to a data use agreement.",
        "authors": [
            {"name": "Sana Malik", "email": "sana.malik@example.org", "corresponding": True, "scenario": "dua"},
        ],
        "reported": {"participants": 340, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.004",
        "title": "Community health workers and hypertension control in Khyber Pakhtunkhwa",
        "journal": "Sandbox Public Health",
        "year": 2024,
        "statement": "Data can be obtained from the authors on request.",
        "authors": [
            {"name": "Omar Farooq", "email": "omar.farooq@example.org", "corresponding": True, "scenario": "bounce"},
            {"name": "Hina Javed", "email": "hina.javed@example.org", "corresponding": False, "scenario": "yes"},
        ],
        "reported": {"participants": 450, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.005",
        "title": "Iron folic acid versus multiple micronutrients in pregnancy: a Karachi cohort",
        "journal": "Sandbox Maternal Health",
        "year": 2025,
        "statement": "The data that support the findings of this study are available from the corresponding author upon reasonable request.",
        "authors": [
            {"name": "Nadia Hussain", "email": "nadia.hussain@example.org", "corresponding": True, "scenario": "silent"},
            {"name": "Tariq Mehmood", "email": "tariq.mehmood@example.org", "corresponding": False, "scenario": "coauthor_has_it"},
        ],
        "reported": {"participants": 600, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.006",
        "title": "Mindfulness training and exam anxiety in medical students",
        "journal": "Sandbox Medical Education",
        "year": 2023,
        "statement": "Data are available on request from the corresponding author.",
        "authors": [
            {"name": "Fatima Zaidi", "email": "fatima.zaidi@example.org", "corresponding": True, "scenario": "protocol"},
        ],
        "reported": {"participants": 90, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.007",
        "title": "Probiotics for antibiotic-associated diarrhoea in hospitalised adults",
        "journal": "Sandbox Gastroenterology",
        "year": 2022,
        "statement": "Data are available from the corresponding author upon reasonable request.",
        "authors": [
            {"name": "Kamran Shah", "email": "kamran.shah@example.org", "corresponding": True, "scenario": "refuse"},
        ],
        "reported": {"participants": 150, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.008",
        "title": "Yoga and lower back pain in office workers in Islamabad",
        "journal": "Sandbox Physiotherapy",
        "year": 2024,
        "statement": "The data are available from the authors upon request.",
        "authors": [
            {"name": "Zainab Abbas", "email": "zainab.abbas@example.org", "corresponding": True, "scenario": "ooo_then_yes"},
        ],
        "reported": {"participants": 80, "arms": 2},
    },
    {
        "doi": "10.5555/sandbox.009",
        "title": "Salt reduction counselling and blood pressure in primary care in Multan",
        "journal": "Sandbox Public Health",
        "year": 2025,
        "statement": "The anonymised participant data are openly available in the Sandbox Data Repository.",
        "authors": [
            {"name": "Asad Raza", "email": "asad.raza@example.org", "corresponding": True, "scenario": "yes"},
        ],
        "reported": {"participants": 210, "arms": 2},
        # A made-up dataset record, the way DataCite links a dataset to its article.
        "datasets": [{"url": "https://data.example.org/sandbox-009", "label": "Sandbox Data Repository: salt reduction trial data",
                      "source": "DataCite"}],
    },
    {
        "doi": "10.5555/sandbox.010",
        "title": "School breakfast and attention in primary pupils in Quetta",
        "journal": "Sandbox Paediatrics",
        "year": 2023,
        "statement": "Not applicable.",
        "authors": [
            {"name": "Mehwish Kakar", "email": "mehwish.kakar@example.org", "corresponding": True, "scenario": "yes"},
        ],
        "reported": {"participants": 160, "arms": 2},
    },
]

EDITORS = {
    "Sandbox Public Health": "editor.publichealth@example.org",
    "Sandbox Maternal Health": "editor.maternal@example.org",
}

DATA_POLICIES = {
    "Sandbox Maternal Health": "Authors must make data supporting their findings available on request. "
                               "If authors do not respond, readers may contact the editorial office.",
}


def paper_by_doi(doi):
    doi = doi.strip().lower()
    return next((p for p in PAPERS if p["doi"] == doi), None)


def author_by_email(email):
    email = email.strip().lower()
    for paper in PAPERS:
        for author in paper["authors"]:
            if author["email"] == email:
                return paper, author
    return None, None


def full_text(paper):
    lines = [paper["title"], f"{paper['journal']}, {paper['year']}", ""]
    for author in paper["authors"]:
        mark = " (corresponding author)" if author["corresponding"] else ""
        lines.append(f"{author['name']}, {author['email']}{mark}")
    lines += [
        "",
        f"Methods: {paper['reported']['participants']} participants were randomised to "
        f"{paper['reported']['arms']} arms.",
        "",
        "Data availability statement",
        paper["statement"],
    ]
    return "\n".join(lines)


def _csv(rows, arms=2):
    header = "participant_id,arm,age,sex,outcome"
    body = [f"P{n:03d},{'A' if n % arms else 'B'},{30 + n % 40},{'F' if n % 2 else 'M'},{n % 3}" for n in range(1, rows + 1)]
    return "\n".join([header] + body) + "\n"


# Each scenario: list of (hours after our email, reply). A reply may carry a file.
def replies_for(scenario, paper, author, kind):
    first = author["name"].split()[0]
    if scenario == "bounce":
        return [(0, {"from": "mailer-daemon@example.org", "subject": "Delivery Status Notification (Failure)",
                     "body": f"Your message to {author['email']} could not be delivered. The address does not exist."})]
    if scenario == "yes":
        return [(72, {"subject": "Re: data request", "body": f"Dear colleague,\n\nPlease find the anonymised dataset attached. "
                      f"Good luck with your review.\n\n{author['name']}",
                      "file": {"name": "dataset.csv", "content": _csv(paper["reported"]["participants"])}})]
    if scenario == "partial":
        return [(48, {"subject": "Re: data request", "body": f"Hello,\n\nI can only share the data for the intervention arm, "
                      f"attached.\n\n{first}",
                      "file": {"name": "intervention_arm.csv", "content": _csv(paper["reported"]["participants"] // 2, arms=1)}})]
    if scenario == "dua":
        return [(24, {"subject": "Re: data request", "body": "Dear researcher,\n\nWe can share the data once a data use "
                      "agreement is signed by you and your supervisor. Our template is in the body of this email: the data "
                      "may only be used for the stated review, not shared onward, and deleted after publication.\n\n"
                      f"{author['name']}"})]
    if scenario == "protocol":
        return [(36, {"subject": "Re: data request", "body": "Thank you for your interest. Before sharing, please send me "
                      f"your registered review protocol so I can check the planned analysis.\n\n{first}"})]
    if scenario == "refuse":
        return [(96, {"subject": "Re: data request", "body": "I am sorry, our ethics approval does not allow sharing of "
                      f"participant level data.\n\n{author['name']}"})]
    if scenario == "ooo_then_yes":
        if kind == "reminder":
            return [(30, {"subject": "Re: data request", "body": "Back now, sorry for the delay. Data attached.\n\n"
                          f"{first}", "file": {"name": "data.csv", "content": _csv(paper["reported"]["participants"])}})]
        return [(0, {"subject": "Automatic reply: out of office", "body": f"I am away until next month with limited access "
                     f"to email.\n\n{author['name']}"})]
    if scenario == "coauthor_has_it":
        return [(60, {"subject": "Re: data request", "body": "I managed the data for this trial. The file is attached.\n\n"
                      f"{author['name']}",
                      "file": {"name": "trial_data.csv", "content": _csv(paper["reported"]["participants"])}})]
    return []


def editor_reply(journal):
    return [(120, {"subject": "Re: data availability", "body": "Thank you for contacting the editorial office. We have "
                   "written to the authors reminding them of the journal's data policy.\n\nEditorial Office"})]
