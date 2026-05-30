import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from backend.jobs.fetchers.cbs import fetch_cbs_metadata, fetch_endpoint_metadata
import httpx

@pytest.fixture(autouse=True)
def mock_get_metadata_session():
    with patch("backend.jobs.fetchers.cbs.get_metadata_session") as mock:
        yield mock

@pytest.fixture(autouse=True)
def mock_get_or_create_cbs_source():
    with patch("backend.jobs.fetchers.cbs.get_or_create_cbs_source") as mock:
        yield mock

@pytest.mark.asyncio
async def test_fetch_endpoint_metadata_success():
    client = AsyncMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {"value": ["cat1", "cat2"]}
    client.get.return_value = mock_response

    result = await fetch_endpoint_metadata(client, "test-id")

    assert result == {"url": "https://opendata.cbs.nl/ODataApi/odata/test-id", "categories": ["cat1", "cat2"]}
    client.get.assert_called_once()
