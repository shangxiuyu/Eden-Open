"""HTTP surface for custom web-agent metadata discovery."""

from pydantic import BaseModel
from fastapi import APIRouter

from ahub.security import require_capability
from ahub.web_metadata import fetch_url_metadata


router = APIRouter()


class UrlMetadataSchema(BaseModel):
    url: str


@router.post("/api/url-metadata")
async def get_url_metadata(data: UrlMetadataSchema):
    """Best-effort page metadata used when connecting custom web chatbots."""
    require_capability("server_url_adapter")
    try:
        metadata = await fetch_url_metadata(data.url)
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    return {"success": True, "metadata": metadata}
