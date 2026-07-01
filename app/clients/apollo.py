import httpx

from app.config import settings


class ApolloClient:
    """Minimal Apollo client. Docs: https://docs.apollo.io/reference"""

    def __init__(self) -> None:
        self.base_url = settings.apollo_base_url
        self.api_key = settings.apollo_api_key

    def _headers(self) -> dict:
        return {
            "Cache-Control": "no-cache",
            "Content-Type": "application/json",
            "X-Api-Key": self.api_key,
        }

    async def search_people(
        self,
        titles: list[str] | None = None,
        industries: list[str] | None = None,
        company_size: list[str] | None = None,
        locations: list[str] | None = None,
        page: int = 1,
        per_page: int = 100,
    ) -> dict:
        payload = {
            "page": page,
            "per_page": per_page,
            "person_titles": titles or [],
            "organization_industries": industries or [],
            "organization_num_employees_ranges": company_size or [],
            "person_locations": locations or [],
        }
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/mixed_people/search",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return r.json()

    async def enrich_person(self, email: str | None = None, apollo_id: str | None = None) -> dict:
        payload = {}
        if email:
            payload["email"] = email
        if apollo_id:
            payload["id"] = apollo_id
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"{self.base_url}/people/match",
                headers=self._headers(),
                json=payload,
            )
            r.raise_for_status()
            return r.json()
