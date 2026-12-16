"""Deterministic ATS keyword matching, similar to what Jobscan-style tools and
ATS "match score" features do: find the hard-skill and role keywords in the job
description, then measure how many appear in the resume (counting synonyms
and acronyms as the same term).

The score is a guide, not the goal. A resume stuffed with keywords that a
recruiter can't connect to real work loses at the human stage. That is why the
tailor only adds keywords your master resume can back up."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# canonical term -> variants (all matched case-insensitively, on word boundaries)
LEXICON: dict[str, list[str]] = {
    # ServiceNow products / modules
    "ServiceNow": ["servicenow", "service now", "snow platform", "now platform"],
    "ITSM": ["itsm", "it service management"],
    "ITOM": ["itom", "it operations management"],
    "ITBM / SPM": ["itbm", "spm", "strategic portfolio management", "it business management"],
    "HRSD": ["hrsd", "hr service delivery", "human resources service delivery"],
    "IRM / GRC": ["irm", "grc", "integrated risk management", "governance, risk", "governance risk and compliance"],
    "Policy & Compliance": ["policy and compliance", "policy & compliance", "compliance management"],
    "Risk Management": ["risk management"],
    "Business Continuity (BCM)": ["bcm", "business continuity", "business continuity management"],
    "Business Impact Analysis": ["bia", "business impact analysis"],
    "CSM": ["csm", "customer service management"],
    "FSM": ["fsm", "field service management"],
    "SecOps": ["secops", "security operations", "secops module"],
    "CMDB": ["cmdb", "configuration management database"],
    "Service Catalog": ["service catalog", "catalog items", "record producer"],
    "Service Portal": ["service portal", "employee center", "employee service center", "esc portal"],
    "Flow Designer": ["flow designer", "workflow editor", "workflow studio"],
    "Knowledge Management": ["knowledge management", "knowledge base", "knowledge articles", "knowledge content"],
    "Case Management": ["case management"],
    "Incident Management": ["incident management"],
    "Problem Management": ["problem management"],
    "Change Management": ["change management"],
    "Request Management": ["request management", "request fulfillment"],
    "Asset Management": ["asset management", "sam pro", "software asset management", "hardware asset management"],
    "Performance Analytics": ["performance analytics", "pa dashboards"],
    "Integration Hub": ["integrationhub", "integration hub"],
    "ACLs / Access Controls": ["acl", "acls", "access controls", "role-based access", "rbac"],
    "Now Assist / GenAI": ["now assist", "generative ai", "genai"],
    "CSA certification": ["csa", "certified system administrator", "system administrator certification"],
    "CIS certification": ["cis-", "certified implementation specialist"],
    "ITIL": ["itil"],
    # Business analysis
    "Business Analysis": ["business analysis", "business analyst"],
    "Requirements Gathering": ["requirements gathering", "requirements elicitation", "gather requirements",
                               "gathering requirements", "elicit requirements", "business requirements"],
    "Functional Requirements": ["functional requirements", "functional specifications", "non-functional requirements"],
    "User Stories": ["user stories", "user story"],
    "Acceptance Criteria": ["acceptance criteria"],
    "Test Scenarios / Test Cases": ["test scenarios", "test cases", "test scripts"],
    "UAT": ["uat", "user acceptance testing", "user acceptance"],
    "QA / Testing": ["quality assurance", "qa testing", "regression testing", "functional testing", "testing"],
    "Process Mapping": ["process mapping", "process maps", "process flows", "workflow diagrams", "swimlane", "bpmn"],
    "Gap Analysis": ["gap analysis", "fit-gap", "fit gap", "fit/gap"],
    "Current/Future State": ["current state", "future state", "as-is", "to-be"],
    "Process Improvement": ["process improvement", "streamline processes", "process optimization", "continuous improvement"],
    "Stakeholder Management": ["stakeholder management", "stakeholder engagement", "stakeholders"],
    "Documentation": ["documentation", "brd", "business requirements document", "frd"],
    "Data Validation / SQL": ["sql", "data validation"],
    "Data Analysis": ["data analysis", "reporting", "dashboards"],
    "Workflow Design": ["workflow design", "workflows", "workflow"],
    "Integrations": ["integrations", "integration", "api", "apis", "rest api", "restful"],
    "Configuration": ["configuration", "configure", "configuring"],
    "Implementation": ["implementation", "implementations", "rollout", "deployment"],
    "Vendor Management": ["vendor management", "vendors", "third-party"],
    "Governance": ["governance"],
    "Regulatory Compliance": ["regulatory", "compliance", "audit", "sox"],
    "Defect Management": ["defect management", "defects", "defect triage", "bug tracking"],
    "Release Management": ["release management", "release readiness", "release planning", "go-live", "cutover"],
    "Training / Enablement": ["training", "enablement", "end-user training", "adoption"],
    # Agile / product
    "Agile": ["agile"],
    "Scrum": ["scrum"],
    "SAFe": ["scaled agile", "safe agile", "safe framework", "safe 5", "safe 6", "safe®"],
    "Kanban": ["kanban"],
    "Backlog Management": ["backlog management", "backlog refinement", "backlog grooming", "product backlog", "backlog"],
    "Sprint Planning": ["sprint planning", "sprints", "sprint"],
    "Prioritization": ["prioritization", "prioritize", "prioritizing"],
    "Product Owner": ["product owner", "product ownership"],
    "Product Management": ["product management", "product roadmap", "roadmap"],
    "MVP": ["mvp", "minimum viable product"],
    "KPIs / Metrics": ["kpis", "kpi", "metrics", "okrs"],
    "Cross-functional Collaboration": ["cross-functional", "cross functional"],
    "SDLC": ["sdlc", "software development life cycle", "development lifecycle"],
    # Tools
    "Jira": ["jira"],
    "Confluence": ["confluence"],
    "Azure DevOps": ["azure devops", "ado"],
    "Visio": ["visio"],
    "Lucidchart": ["lucidchart", "lucid"],
    "Miro": ["miro"],
    "Excel": ["excel"],
    "Power BI": ["power bi"],
    "Tableau": ["tableau"],
    "Salesforce": ["salesforce"],
    "Zendesk": ["zendesk"],
    "Workday": ["workday"],
    "SharePoint": ["sharepoint"],
    "Smartsheet": ["smartsheet"],
    "Asana": ["asana"],
    # Domains
    "Employee Experience": ["employee experience", "employee self-service", "self-service"],
    "Customer Experience": ["customer experience", "cx"],
    "Financial Services": ["financial services", "banking", "bank"],
    "Healthcare": ["healthcare", "hipaa"],
    "Federal / Public Sector": ["federal", "public sector", "government"],
    "SaaS": ["saas", "multi-tenant"],
    "AI": ["artificial intelligence", "ai-driven", "ai assistant", "machine learning", " ai "],
}

_COMPILED = {
    canon: [re.compile(r"(?<![a-z0-9])" + re.escape(v.strip()) + r"(?![a-z0-9])", re.I) for v in variants]
    for canon, variants in LEXICON.items()
}

REQUIRED_HDR = re.compile(r"(required|requirements|qualifications|must have|what you.ll need|you have|basic)", re.I)
PREFERRED_HDR = re.compile(r"(preferred|nice to have|bonus|plus|desired)", re.I)


@dataclass
class Keyword:
    term: str
    weight: float
    variants: list[str] = field(default_factory=list)


@dataclass
class MatchResult:
    score: float                    # 0-100
    matched: list[str]
    missing: list[str]
    keywords: list[Keyword]

    def summary(self) -> str:
        return f"{self.score:.0f}% ({len(self.matched)}/{len(self.keywords)} keywords)"


def _count(canon: str, text: str) -> int:
    return sum(len(p.findall(text)) for p in _COMPILED[canon])


def extract_keywords(jd: str, extra: list[str] | None = None, top: int = 35) -> list[Keyword]:
    """Weighted keywords from a job description. `extra` is LLM-extracted
    terms (anything not in the lexicon) which are matched literally."""
    # Split into required / preferred zones for weighting.
    lines = jd.splitlines()
    zone_weight = []
    w = 1.0
    for line in lines:
        if len(line) < 80 and REQUIRED_HDR.search(line):
            w = 1.5
        elif len(line) < 80 and PREFERRED_HDR.search(line):
            w = 0.8
        zone_weight.append(w)
    kws: dict[str, Keyword] = {}
    for canon in LEXICON:
        score = 0.0
        for line, zw in zip(lines, zone_weight):
            n = _count(canon, line)
            if n:
                score += zw * min(n, 3)
        if score:
            kws[canon] = Keyword(canon, score, LEXICON[canon])
    if _count("ServiceNow", jd):
        kws.setdefault("ServiceNow", Keyword("ServiceNow", 3, LEXICON["ServiceNow"])).weight += 3
    for term in extra or []:
        t = term.strip()
        if not t or any(t.lower() in [v.lower() for v in k.variants] + [k.term.lower()] for k in kws.values()):
            continue
        hits = len(re.findall(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", jd, re.I))
        kws[t] = Keyword(t, 1.0 + min(hits, 3) * 0.5, [t])
    ranked = sorted(kws.values(), key=lambda k: -k.weight)
    return ranked[:top]


def has_term(kw: Keyword, text: str) -> bool:
    if kw.term in _COMPILED:
        return _count(kw.term, text) > 0
    return any(re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", text, re.I) for v in kw.variants)


def match(resume_text: str, keywords: list[Keyword]) -> MatchResult:
    if not keywords:
        return MatchResult(0, [], [], [])
    total = sum(k.weight for k in keywords)
    matched, missing, got = [], [], 0.0
    for k in keywords:
        if has_term(k, resume_text):
            matched.append(k.term)
            got += k.weight
        else:
            missing.append(k.term)
    return MatchResult(round(100 * got / total, 1), matched, missing, keywords)


def title_in_resume(job_title: str, resume_text: str) -> bool:
    core = re.sub(r"\(.*?\)|[-–|,].*$", "", job_title).strip()
    return bool(core) and core.lower() in resume_text.lower()
