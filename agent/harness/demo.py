"""Offline demo fixtures — fictional companies, no live APIs."""
from __future__ import annotations

from typing import Any

DEMO_SEEDS: list[dict[str, Any]] = [
    {
        "company_name": "Northwind Analytics",
        "website": "https://northwind-analytics.example",
        "location": "Austin, US",
        "industry": "B2B software",
        "source_url": "https://example.com/directory/northwind",
    },
    {
        "company_name": "Harbor & Pine Logistics",
        "website": "https://harborpine.example",
        "location": "Rotterdam, NL",
        "industry": "logistics",
        "source_url": "https://example.com/directory/harborpine",
    },
    {
        "company_name": "Northwind Analytics",
        "website": "https://northwind-analytics.example",
        "location": "Austin, US",
        "industry": "B2B software",
        "source_url": "https://example.com/directory/northwind-dup",
    },
    {
        "company_name": "Cedar Clinic Group",
        "website": "https://cedarclinic.example",
        "location": "Manchester, UK",
        "industry": "healthcare services",
        "source_url": "https://example.com/directory/cedar",
    },
]

DEMO_ENRICHMENT: dict[str, dict[str, Any]] = {
    "Northwind Analytics": {
        "website_summary": "B2B analytics platform for operations teams. Hiring data engineers.",
        "services_offered": ["operations analytics", "workflow automation"],
        "decision_maker_name": "Alex Rivera",
        "decision_maker_title": "VP Operations",
        "decision_maker_email": "alex.rivera@northwind-analytics.example",
        "decision_maker_linkedin": "https://www.linkedin.com/in/example-alex-rivera",
    },
    "Harbor & Pine Logistics": {
        "website_summary": "Regional freight and warehouse operator. Manual intake is a pain point.",
        "services_offered": ["freight", "warehousing"],
        "decision_maker_name": "Sam Okonkwo",
        "decision_maker_title": "Operations Director",
        "decision_maker_email": "sam.okonkwo@harborpine.example",
        "decision_maker_linkedin": "https://www.linkedin.com/in/example-sam-okonkwo",
    },
    "Cedar Clinic Group": {
        "website_summary": "Multi-site clinic operator. Website mentions patient intake delays.",
        "services_offered": ["outpatient care"],
        "decision_maker_name": "Jordan Lee",
        "decision_maker_title": "Managing Director",
        "decision_maker_email": "jordan.lee@cedarclinic.example",
        "decision_maker_linkedin": "https://www.linkedin.com/in/example-jordan-lee",
    },
}

DEMO_SENDER_TERMS = ("workflow automation", "intake", "operations analytics", "manual intake")
