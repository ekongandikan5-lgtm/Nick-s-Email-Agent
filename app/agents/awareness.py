"""
Loads awareness templates, renders with lead vars, and pushes the lead
into the configured Smartlead awareness campaign.
"""

import pathlib

from jinja2 import Template

from app.clients.smartlead import SmartleadClient
from app.db.models import Lead, LeadStatus

TEMPLATE_DIR = pathlib.Path(__file__).parent.parent / "templates" / "awareness"
SEQUENCE = ["01_welcome", "02_proof", "03_objection", "04_breakup"]
DELAYS_DAYS = [0, 3, 7, 14]


def load_template(name: str, vars: dict) -> dict:
    raw = (TEMPLATE_DIR / f"{name}.md").read_text(encoding="utf-8")
    subject_line, body = raw.split("\n", 1)
    subject = subject_line.replace("Subject:", "").strip()
    return {
        "subject": Template(subject).render(**vars),
        "email_body": Template(body.strip()).render(**vars),
    }


def build_sequence(vars: dict) -> list[dict]:
    return [
        {
            "seq_number": i + 1,
            "seq_delay_details": {"delay_in_days": DELAYS_DAYS[i]},
            "variants": [load_template(name, vars)],
        }
        for i, name in enumerate(SEQUENCE)
    ]


async def enroll_lead(lead: Lead, awareness_campaign_id: int, render_vars: dict) -> dict:
    """Move a single engaged lead into the awareness campaign."""
    client = SmartleadClient()
    payload = [
        {
            "email": lead.email,
            "first_name": (lead.full_name or "").split(" ")[0],
            "last_name": " ".join((lead.full_name or "").split(" ")[1:]) or None,
            "company_name": lead.company,
            "custom_fields": render_vars,
        }
    ]
    result = await client.add_leads(awareness_campaign_id, payload)
    lead.status = LeadStatus.AWARENESS
    return result
