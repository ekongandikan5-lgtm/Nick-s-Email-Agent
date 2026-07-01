import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)

# --- Actor IDs per platform ---
ACTOR_IDS = {
    "google_maps": "AabCualFIriz3X6Fs",
    "facebook": "KoJrdxJCTtpon81KY",
    "instagram": "shu8hvrXbJbY3Eb9W",
    "linkedin": "2SyF0bVxmgGr8IVCZ",
}

APIFY_BASE_URL = "https://api.apify.com/v2"
MAX_LEADS = 300


async def run_actor(actor_id: str, run_input: dict) -> list[dict]:
   url = f"{APIFY_BASE_URL}/acts/{actor_id}/run-sync-get-dataset-items"
   params = {"token": settings.apify_api_key}

   async with httpx.AsyncClient(timeout=180.0) as client:
        logger.info("Starting Apify actor: %s", actor_id)
        resp = await client.post(url, params=params, json=run_input)
        if resp.status_code != 200:
                logger.error("Apify error %s: %s", resp.status_code, resp.text)
        resp.raise_for_status()
        items = resp.json()
        logger.info("Apify actor %s returned %d raw items", actor_id, len(items))
        return items


async def find_email_via_hunter(full_name: str, website: str) -> str:
    if not website or not full_name:
        return ""

    domain = website.replace("https://", "").replace("http://", "").split("/")[0]
    name_parts = full_name.strip().split(" ")
    first_name = name_parts[0] if len(name_parts) > 0 else ""
    last_name = name_parts[-1] if len(name_parts) > 1 else ""

    url = "https://api.hunter.io/v2/email-finder"
    params = {
        "domain": domain,
        "first_name": first_name,
        "last_name": last_name,
        "api_key": settings.hunter_api_key,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
            email = data.get("data", {}).get("email", "")
            if email:
                logger.info("Hunter.io found email for %s: %s", full_name, email)
            else:
                logger.info("Hunter.io found no email for %s", full_name)
            return email or ""
    except Exception as e:
        logger.warning("Hunter.io error for %s: %s", full_name, e)
        return ""


async def scrape_leads(
    platform: str,
    icp: str,
    locations: list[str] | None = None,
    max_leads: int = MAX_LEADS,
) -> list[dict]:
    platform = platform.lower().strip()

    if platform not in ACTOR_IDS:
        logger.warning("Unknown platform '%s', defaulting to google_maps", platform)
        platform = "google_maps"

    actor_id = ACTOR_IDS[platform]
    logger.info("Scraping platform=%s icp=%s max=%d", platform, icp, max_leads)

    if platform == "google_maps":
        search_queries = []
        if locations:
            for loc in locations:
                search_queries.append(f"{icp} in {loc}")
        else:
            search_queries.append(icp)

        run_input = {
            "searchStringsArray": search_queries,
            "maxCrawledPlacesPerSearch": max_leads,
            "language": "en",
            "countryCode": "us",
        }

    elif platform == "facebook":
        run_input = {
            "queries": [icp],
            "maxResults": max_leads,
            "country": "US",
        }

    elif platform == "instagram":
        run_input = {
            "hashtags": [icp.replace(" ", "").lower()],
            "resultsLimit": max_leads,
        }

    elif platform == "linkedin":
        run_input = {
            "searchQuery": icp,
            "maxResults": max_leads,
            "location": locations[0] if locations else "United States",
        }

    else:
        run_input = {
            "searchQuery": icp,
            "maxResults": max_leads,
        }

    raw_leads = await run_actor(actor_id, run_input)
    normalized = _normalize_leads(platform, raw_leads)
    quality_leads = _filter_quality(normalized)
    enriched = await _enrich_emails(quality_leads)

    logger.info("Final lead count after filter + enrichment: %d", len(enriched))
    return enriched


def _normalize_leads(platform: str, raw_leads: list[dict]) -> list[dict]:
    normalized = []

    for item in raw_leads:
        if platform == "google_maps":
            lead = {
                "full_name": item.get("title", ""),
                "company": item.get("title", ""),
                "title": item.get("categoryName", ""),
                "email": item.get("email", ""),
                "phone": item.get("phone", ""),
                "website": item.get("website", ""),
                "location": item.get("address", ""),
                "platform": "google_maps",
            }

        elif platform == "facebook":
            lead = {
                "full_name": item.get("name", ""),
                "company": item.get("name", ""),
                "title": item.get("category", ""),
                "email": item.get("email", ""),
                "phone": item.get("phone", ""),
                "website": item.get("website", ""),
                "location": item.get("location", ""),
                "platform": "facebook",
            }

        elif platform == "instagram":
            lead = {
                "full_name": item.get("fullName", ""),
                "company": item.get("username", ""),
                "title": "",
                "email": item.get("businessEmail", ""),
                "phone": item.get("businessPhoneNumber", ""),
                "website": item.get("externalUrl", ""),
                "location": item.get("city", ""),
                "platform": "instagram",
            }

        elif platform == "linkedin":
            lead = {
                "full_name": item.get("fullName", ""),
                "company": item.get("companyName", ""),
                "title": item.get("title", ""),
                "email": item.get("email", ""),
                "phone": "",
                "website": item.get("companyWebsite", ""),
                "location": item.get("location", ""),
                "platform": "linkedin",
            }

        else:
            lead = item

        if lead.get("full_name"):
            normalized.append(lead)

    logger.info("Normalized %d leads from %s", len(normalized), platform)
    return normalized


def _filter_quality(leads: list[dict]) -> list[dict]:
    quality = []
    for lead in leads:
        if not lead.get("website"):
            logger.info("Dropping lead '%s' — no website", lead.get("full_name"))
            continue
        if not lead.get("email"):
            lead["email"] = "no_email"
        quality.append(lead)

    logger.info("Quality filter: %d leads passed out of %d", len(quality), len(leads))
    return quality


async def _enrich_emails(leads: list[dict]) -> list[dict]:
    for lead in leads:
        if lead.get("email") == "no_email":
            found = await find_email_via_hunter(
                full_name=lead.get("full_name", ""),
                website=lead.get("website", ""),
            )
            if found:
                lead["email"] = found
    return leads