from autopilot.resume.parser import _split_items, resume_text, tidy


def test_parses_contact_and_sections(master):
    c = master["contact"]
    assert master["name"] == "Saurabh Agrawal"
    assert c["email"] == "saurabhag012@gmail.com" and c["phone"] == "+91 7030126522"
    assert c["linkedin"].startswith("https://www.linkedin.com/in/")
    assert c["location"] == "Pune, Maharashtra, India"
    assert c["portfolio"] == "https://saurabh-portfolio-three.vercel.app/"
    assert "Professional Summary" not in master["summary"] and master["summary"].startswith("DevOps")


def test_parses_roles_and_bullets(master):
    roles = master["experience"]
    assert [len(r["bullets"]) for r in roles] == [6, 4, 2]
    assert roles[0]["dates"] == "Dec 2025 – Present"            # 'Company | City | Dates' line
    assert roles[0]["company"] == "iEnergizer IT Services Pvt Ltd" and roles[0]["location"] == "Noida, India"
    assert roles[1]["company"] == "Immersive Pvt Ltd"
    assert roles[2]["title"] == "Full Stack Web Developer Intern (DevOps-focused)"   # title above the company
    first = roles[0]["bullets"][0]
    assert first["label"] == "" and first["text"].startswith("Manage AWS infrastructure on EKS")
    assert roles[0]["bullets"][2]["text"].endswith("AWS Cost Explorer.")             # wrapped line folded in


def test_skills_projects_and_certs(master):
    cloud = master["skills"][0]
    assert cloud["items"][-1] == "GCP"            # unclosed '(' in the PDF no longer swallows GCP
    assert len(master["projects"]) == 2
    certs = master["certifications"]
    assert certs[0] == {"text": "AWS Certified Solutions Architect – Associate", "dates": ""}
    assert certs[1]["dates"] == "Mar 2026 – Mar 2029"            # '(dates)' and '| Verify credential' split off


def test_every_bullet_is_in_resume_text(master):
    text = resume_text(master)
    for role in master["experience"]:
        for b in role["bullets"]:
            assert b["text"] in text


def test_tidy_and_split():
    assert tidy("Pune , Maharashtra ( IN )") == "Pune, Maharashtra (IN)"
    assert tidy("Configured (.wasm, .js, .data)") == "Configured (.wasm, .js, .data)"
    assert _split_items("Docker, Kubernetes (EKS, AKS, GKE), Helm") == ["Docker", "Kubernetes (EKS, AKS, GKE)", "Helm"]
