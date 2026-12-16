"""End-to-end: add a pasted job -> score -> tailor -> packet on disk (Claude stubbed)."""
from jobbot import config, pipeline, tailor
from jobbot.db import DB

from .test_core import good_tailored


def test_add_text_end_to_end(monkeypatch, tmp_path, master):
    monkeypatch.setattr(config, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "master_resume", lambda: master)
    monkeypatch.setattr(config, "settings", lambda: {"model": "x", "effort_tailor": "low", "effort_score": "low",
                                                     "pdf": False, "cover_letter": True, "browser_path": ""})
    calls = []

    def fake(system, user, schema, **kw):
        calls.append(schema.__name__)
        assert "alex@example.com" not in system, "contact details must not be sent to the model"
        if schema is tailor.FitAssessment:
            return tailor.FitAssessment(fit_score=8, role_type="ServiceNow BSA", seniority_match="good match",
                                        reasons=["HRSD match"], red_flags=[], must_have_requirements=["HRSD"],
                                        keywords=["Employee Center", "HRSD"])
        return good_tailored()

    monkeypatch.setattr(tailor, "structured", fake)
    db = DB(tmp_path / "t.sqlite")
    row = pipeline.add_text(db, "ServiceNow HRSD Business Analyst\nRemote. Requirements: ServiceNow HRSD, Jira, user stories, "
                                "acceptance criteria, UAT, Employee Center.", title="ServiceNow HRSD BA", company="Globex",
                            url="https://job-boards.greenhouse.io/globex/jobs/1")
    assert calls == ["FitAssessment", "TailoredResume"]
    assert row["status"] == "tailored" and row["fit_score"] == 8
    assert row["ats_after"] is not None
    out = tmp_path / "out" / "applications"
    packet = next(out.iterdir())
    names = {p.name for p in packet.iterdir()}
    assert {"Alex_Rivera_Resume.docx", "Alex_Rivera_Cover_Letter.docx", "README.md", "resume.txt"} <= names
    md = (packet / "README.md").read_text()
    assert "ATS keyword match" in md and "Fit: 8/10" in md
    # duplicate add is ignored
    inserted, _ = db.upsert_job(db.job(db.get(row["key"])))
    assert not inserted
