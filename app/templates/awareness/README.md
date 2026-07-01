# Awareness Sequence

4-email plain-text nurture sequence triggered when a lead's engagement score crosses the threshold (see `app/agents/engagement_scorer.py`).

## Why plain text

- **Better deliverability** — HTML emails get filtered to Promotions; plain text lands in Primary.
- **Higher reply rate** — looks like a 1:1 email from a person, not a marketing blast.
- **Mobile-first by default** — no broken layouts.
- **Faster to load, easier to read.**

## The sequence

| # | Email | Send when | Goal |
|---|---|---|---|
| 1 | `01_welcome.md` | Day 0 (immediately after qualification) | Re-introduce + share 1 piece of value (Loom) |
| 2 | `02_proof.md` | Day 3 | Social proof via similar customer story |
| 3 | `03_objection.md` | Day 7 | Pre-empt the 3 most common objections |
| 4 | `04_breakup.md` | Day 14 | Last touch — "closing your file" framing usually gets a response |

## Variables

All emails use `{{variable_name}}` placeholders. Required per-lead variables:

- `first_name`, `company`, `title_role_group`
- `similar_company`, `similar_company_descriptor`
- `pain_point_one_sentence`, `pain_point_short`
- `metric_one`, `metric_two`, `metric_three`
- `competitor`, `competitor_differentiator_one_line`
- `pricing_or_pilot_offer`, `cost_of_inaction_one_line`
- `single_best_resource`, `resource_link`
- `loom_link`, `case_study_link`, `calendar_link`
- `social_proof_one_line`
- `sender_first_name`, `product_name`

Most should be set per-campaign (product, sender, links) — the per-lead bits are populated from Clay enrichment.

## Loading into Smartlead

```python
from jinja2 import Template
import pathlib

def load(name: str, vars: dict) -> dict:
    raw = pathlib.Path(f"app/templates/awareness/{name}.md").read_text()
    subject_line, body = raw.split("\n", 1)
    subject = subject_line.replace("Subject:", "").strip()
    return {
        "subject": Template(subject).render(**vars),
        "email_body": Template(body.strip()).render(**vars),
    }
```

Then push as Smartlead sequence variants.
