import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from backend.jobs.fetchers.pdok import fetch_pdok_metadata, fetch_ogc_api_info
import httpx

@pytest.fixture(autouse=True)
def mock_get_metadata_session():
    with patch("backend.jobs.fetchers.pdok.get_metadata_session") as mock:
        yield mock

@pytest.fixture(autouse=True)
def mock_get_or_create_pdok_source():
    with patch("backend.jobs.fetchers.pdok.get_or_create_pdok_source") as mock:
        yield mock

@pytest.mark.asyncio
async def test_fetch_ogc_api_info_success():
    client = AsyncMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "links": [
            {"href": "http://example.com/tiles", "rel": "tilesets"},
            {"href": "http://example.com/collections", "rel": "data"}
        ]
    }
    client.get.return_value = mock_response

    result = await fetch_ogc_api_info(client, "http://example.com/api")

    assert result["tiles_url"] == "http://example.com/tiles"
    assert result["collections_url"] == "http://example.com/collections"
