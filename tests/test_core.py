from pathlib import Path

import docx

from jobbot import ats
from jobbot.filters import Filter
from jobbot.models import Job
from jobbot.render import render_resume
from jobbot.sources.url import parse_html
from jobbot.tailor import (SkillGroup, TailoredBullet, TailoredResume, TailoredRole, keyword_plan,
                           resume_text, verify)
from jobbot.text import detect_ats

from .conftest import FIX

CFG = {
    "title_include": [r"business (systems? )?analyst", r"product owner"],
    "title_exclude": ["developer", "manager"],
    "must_mention_any": ["servicenow", "irm"],
    "description_exclude": ["ts/sci"],
    "remote": {"required": True, "allowed_countries": ["United States"]},
    "max_age_days": 30,
}


def job(**kw):
    base = dict(title="ServiceNow Business Analyst", company="Acme", url="u", description="ServiceNow HRSD role. Remote.")
    base.update(kw)
    return Job(**base)


def test_filter_rules():
    f = Filter(CFG)
    assert f.check(job()) is None
    assert "title" in f.check(job(title="ServiceNow Developer"))
    assert f.check(job(title="Business Analyst", description="Oracle role, we confirm firm offers. Remote.")) == "no ServiceNow / target keyword in posting"
    assert f.check(job(description="ServiceNow BA, onsite in Dallas", location="Dallas (Hybrid)")) == "not remote"
    assert "location" in f.check(job(countries=["India"]))
    assert f.check(job(description="ServiceNow. TS/SCI required. Remote")).startswith("excluded")
    # manual jobs skip title/keyword rules
    assert f.check(job(title="Salesforce Admin", description="remote"), manual=True) is None


def test_dedupe_key():
    assert job(company="Acme, Inc.").key == job(company="ACME").key
    assert job(title="ServiceNow Business Analyst (Remote)").key == job().key


def test_detect_ats():
    assert detect_ats("https://job-boards.greenhouse.io/acme/jobs/123") == ("greenhouse", "acme", "123")
    assert detect_ats("https://jobs.lever.co/acme/0b5c5b1e-6a2a-4f0e-9a6b-1e2d3c4b5a69/apply")[0:2] == ("lever", "acme")
    assert detect_ats("https://jobs.ashbyhq.com/ramp/34413f8d-26bf-4bbc-8ade-eb309a0e2245")[1] == "ramp"
    assert detect_ats("https://acme.wd5.myworkdayjobs.com/en-US/careers/job/x")[0] == "workday"
    assert detect_ats("https://example.com/careers?gh_jid=555") == ("greenhouse", None, "555")


def test_ats_match():
    jd = "Requirements:\n- ServiceNow HRSD experience\n- Write user stories and acceptance criteria\n- Jira\nPreferred: SAFe"
    kws = ats.extract_keywords(jd)
    terms = [k.term for k in kws]
    assert "ServiceNow" in terms and "HRSD" in terms and "User Stories" in terms
    assert terms[0] == "ServiceNow"
    r = ats.match("ServiceNow HR Service Delivery analyst writing user stories in Jira", kws)
    assert "HRSD" in r.matched and "Acceptance Criteria" in r.missing
    assert 0 < r.score < 100


def test_keyword_plan_split(master):
    j = job(description="ServiceNow HRSD, Jira, user stories, Tableau dashboards, SAFe agile")
    _, sup, unsup = keyword_plan(j, master)
    assert "HRSD" in [k.term for k in sup]
    assert "Tableau" in [k.term for k in unsup]


def good_tailored():
    return TailoredResume(
        headline="ServiceNow Business Systems Analyst | HRSD · Agile",
        summary="Business Systems Analyst with ServiceNow HRSD and ITSM experience.",
        skills=[SkillGroup(category="ServiceNow", items=["ServiceNow HRSD", "Service Catalog"]),
                SkillGroup(category="Tools", items=["Jira", "SQL"])],
        experience=[
            TailoredRole(role_id="acme", bullets=[
                TailoredBullet(source_ids=["acme-stories"], text="Translate needs into Jira user stories with acceptance criteria for a 6-person Agile team."),
                TailoredBullet(source_ids=["acme-hrsd"], text="Support ServiceNow HR Service Delivery (HRSD) case management with HR and Engineering.")]),
            TailoredRole(role_id="beta", bullets=[
                TailoredBullet(source_ids=["beta-itsm"], text="Administered ServiceNow ITSM incident and request processes for 2,000 employees.")]),
        ],
        keywords_used=["HRSD"], unsupported_requirements=["Tableau"],
        cover_letter="Short letter.", interview_prep=["HRSD story"])


def test_verify_clean(master):
    assert verify(good_tailored(), master) == []


def test_verify_catches_fabrication(master):
    t = good_tailored()
    t.experience[1].bullets[0].text = "Administered ServiceNow ITSM for 5,000 employees, cutting MTTR 30%."
    t.experience[0].bullets.append(TailoredBullet(source_ids=["nope"], text="Did things"))
    t.skills[1].items.append("Tableau")
    t.summary += " Expert in Tableau dashboards."
    v = "\n".join(verify(t, master))
    assert "5000" in v and "30%" in v
    t.experience = t.experience[:1]
    v = "\n".join(verify(t, master))
    assert "unknown sources" in v
    assert "Tableau" in v
    assert "Role 'beta' is missing" in v


def test_render_docx_is_ats_safe(tmp_path, master):
    p = render_resume(good_tailored(), master, tmp_path / "r.docx")
    d = docx.Document(str(p))
    text = "\n".join(x.text for x in d.paragraphs)
    assert not d.tables, "no tables (ATS parsers garble them)"
    assert "alex@example.com" in text, "contact info in body, not header"
    for h in ("PROFESSIONAL SUMMARY", "SKILLS", "PROFESSIONAL EXPERIENCE", "EDUCATION"):
        assert h in text
    assert "Acme Financial (via Example Staffing)" in text
    assert resume_text(good_tailored(), master).count("•") == 3


def test_jsonld_parse():
    j = parse_html((FIX / "jobposting.html").read_text(), "https://acme.example/jobs/1")
    assert j.title == "ServiceNow Product Owner" and j.company == "Acme Health"
    assert j.remote is True and "Own the backlog" in j.description


def test_verify_catches_role_inflation(master):
    t = good_tailored()
    t.experience[0].bullets[1].text = "Led the ServiceNow HR Service Delivery (HRSD) program with HR and Engineering."
    assert any("upgrades" in x for x in verify(t, master))


def test_skill_prefs():
    from jobbot.tailor import apply_skill_prefs
    t = good_tailored()
    t.skills[0].items = ["ServiceNow HRSD", "Certified System Administrator (CSA)", "Service Catalog", "ServiceNow IRM / GRC"]
    apply_skill_prefs(t, ["GRC", "IRM", "HRSD"])
    assert t.skills[0].items == ["ServiceNow IRM / GRC", "ServiceNow HRSD", "Service Catalog"]


def test_headline_and_cert_rules(master):
    from jobbot.tailor import apply_skill_prefs, compose_headline
    h = compose_headline("ServiceNow HR Application Analyst | HRSD · ServiceNow GRC/IRM · Certified System Administrator",
                         "Senior Business Systems Analyst", ["GRC", "IRM", "HRSD"])
    assert h == "Senior Business Systems Analyst | ServiceNow GRC/IRM · HRSD"
    t = good_tailored()
    t.skills = [SkillGroup(category="Tools", items=["Jira"]), SkillGroup(category="ServiceNow", items=["HRSD", "IRM / GRC"])]
    apply_skill_prefs(t, ["GRC", "IRM", "HRSD"])
    assert t.skills[0].category == "ServiceNow" and t.skills[0].items[0] == "IRM / GRC"
    t.summary += " ServiceNow Certified System Administrator."
    assert any("certification" in x for x in verify(t, master))


def test_headline_title_mirroring(master):
    from jobbot.tailor import DEFAULT_ALLOWED_TITLES as A, _master_text, headline_title_for as f
    mt = _master_text(master)
    assert f("ServiceNow Business Analyst (Remote)", A, mt) == "ServiceNow Business Analyst"
    assert f("Sr. Business Systems Analyst - Contract", A, mt) == "Senior Business Systems Analyst"
    assert f("Senior Insurance Business Analyst", A, mt) == "Senior Business Analyst"
    assert f("ServiceNow Lead, Business Analyst", A, mt) == ""      # implies a lead role
    assert f("Product Owner", A, mt) == ""                            # not a title held
    assert f("Business Systems Analyst III", A, mt) == "Business Systems Analyst"


def test_cover_letter_required_detection():
    from jobbot.tailor import cover_letter_required as req
    assert req("Please submit a resume and cover letter.")
    assert req("A cover letter is required for consideration.")
    assert req("Please include a brief cover letter describing your interest")
    assert not req("Cover letter (optional)")
    assert not req("ServiceNow BA, remote, user stories")
