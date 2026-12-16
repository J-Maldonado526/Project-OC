"""Fill realistic Greenhouse / Lever / Ashby style forms in a real browser."""
import pytest

from jobbot import config
from jobbot.apply import runner
from jobbot.models import Job

from .conftest import FIX, chromium_path

pytestmark = pytest.mark.skipif(not chromium_path(), reason="no chromium")


@pytest.fixture
def applier(monkeypatch, master, answers, tmp_path):
    monkeypatch.setattr(config, "answers", lambda: answers)
    monkeypatch.setattr(config, "master_resume", lambda: master)
    monkeypatch.setattr(config, "settings", lambda: {"browser_path": chromium_path()})
    monkeypatch.setattr(config, "ROOT", tmp_path)

    def fake_llm(system, user, schema, **kw):
        import json, re
        qs = json.loads(user.split("QUESTIONS:\n", 1)[1])
        out = []
        for q in qs:
            if "interested" in q["question"].lower():
                out.append({"field_id": q["field_id"], "answer": "I have supported ServiceNow HRSD ...", "confident": False})
            elif q["options"]:
                out.append({"field_id": q["field_id"], "answer": q["options"][0], "confident": True})
            else:
                out.append({"field_id": q["field_id"], "answer": "", "confident": False})
        return schema(answers=out)

    monkeypatch.setattr(runner, "structured", fake_llm)
    ap = runner.Applier(db=None, headless=True)
    with ap:
        yield ap


@pytest.fixture
def files(tmp_path):
    pk = tmp_path / "packet"
    pk.mkdir()
    (pk / "Alex_Rivera_Resume.pdf").write_bytes(b"%PDF-1.4 test")
    (pk / "Alex_Rivera_Cover_Letter.pdf").write_bytes(b"%PDF-1.4 test")
    (pk / "cover_letter.txt").write_text("Dear team...")
    return pk


JOB = Job(title="ServiceNow BA", company="Acme", url="x", description="ServiceNow HRSD")


def values(page):
    return page.evaluate("""() => Object.fromEntries(Array.from(document.querySelectorAll('input,select,textarea'))
        .map(e => [e.id || e.name, e.type === 'file' ? e.files.length : (['radio','checkbox'].includes(e.type) ? e.checked : e.value)]))""")


def test_greenhouse(applier, files):
    page = applier.ctx.new_page()
    page.goto((FIX / "greenhouse_form.html").as_uri())
    rep = applier.fill(page, JOB, files / "Alex_Rivera_Resume.pdf", files)
    v = values(page)
    assert v["first_name"] == "Alex" and v["last_name"] == "Rivera" and v["email"] == "alex@example.com"
    assert v["phone"] == "555-555-0100"
    assert v["resume"] == 1 and v["cover_letter"] == 0   # optional: no cover letter
    assert "linkedin.com/in/alex-rivera" in v["question_1"]
    assert v["question_2"] == "Yes" and v["question_3"] == "No"
    assert v["question_4"]  # salary
    assert v["question_5"].startswith("I have supported")
    assert v["gender"] == "Decline To Self Identify"
    assert v["veteran"] == "I am not a protected veteran"
    assert rep.unsure and not rep.unfilled_required
    assert not rep.ready()  # AI-written free text must be reviewed before auto-submit
    assert applier._submit(page) is True


def test_lever(applier, files):
    page = applier.ctx.new_page()
    page.goto((FIX / "lever_form.html").as_uri())
    rep = applier.fill(page, JOB, files / "Alex_Rivera_Resume.pdf", files)
    v = values(page)
    assert v["name"] == "Alex Rivera" and v["email"] == "alex@example.com"
    assert v["resume"] == 1
    assert v["org"] == "Acme Financial"
    assert v["urls[LinkedIn]"].endswith("alex-rivera/")
    assert v["cards[abc][field1]"] == "2"           # years of ServiceNow
    assert v["consent"] is True
    radios = page.locator("input[type=radio]")
    assert radios.nth(0).is_checked()               # open to contract: Yes
    assert not rep.unfilled_required, rep.unfilled_required


def test_ashby(applier, files):
    page = applier.ctx.new_page()
    page.goto((FIX / "ashby_form.html").as_uri())
    rep = applier.fill(page, JOB, files / "Alex_Rivera_Resume.pdf", files)
    v = values(page)
    assert v["_systemfield_name"] == "Alex Rivera"
    assert v["_systemfield_resume"] == 1
    assert v["loc"].startswith("Dallas, Texas")
    assert page.locator("button.on").count() == 1  # a Yes/No answer was clicked


def test_required_cover_letter_is_generated(applier, tmp_path, master):
    import json
    pk = tmp_path / "pk2"
    pk.mkdir()
    (pk / "Alex_Rivera_Resume.pdf").write_bytes(b"%PDF-1.4 test")
    (pk / "Alex_Rivera_Resume.docx").write_bytes(b"x")
    (pk / "tailored.json").write_text(json.dumps({"cover_letter": "I am applying because..."}))
    page = applier.ctx.new_page()
    page.goto((FIX / "greenhouse_form.html").as_uri())
    page.evaluate("document.getElementById('cover_letter').required = true")
    applier.fill(page, JOB, pk / "Alex_Rivera_Resume.pdf", pk)
    assert values(page)["cover_letter"] == 1
    assert (pk / "Alex_Rivera_Cover_Letter.docx").exists()
