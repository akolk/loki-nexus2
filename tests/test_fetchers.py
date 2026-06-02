import pytest
from unittest.mock import patch, MagicMock, AsyncMock
import httpx
from backend.jobs.fetchers.cbs import fetch_endpoint_metadata
from backend.jobs.fetchers.pdok import fetch_ogc_api_info

@pytest.mark.asyncio
async def test_cbs_fetch_endpoint_metadata():
    client = AsyncMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {"value": [{"cat": "1"}]}
    mock_response.raise_for_status = MagicMock()
    client.get.return_value = mock_response

    result = await fetch_endpoint_metadata(client, "test_id")

    client.get.assert_called_once_with("https://opendata.cbs.nl/ODataApi/odata/test_id", timeout=15)
    assert result == {"url": "https://opendata.cbs.nl/ODataApi/odata/test_id", "categories": [{"cat": "1"}]}

@pytest.mark.asyncio
async def test_cbs_fetch_endpoint_metadata_error():
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = Exception("Network Error")

    result = await fetch_endpoint_metadata(client, "test_id")

    assert result is None

@pytest.mark.asyncio
async def test_pdok_fetch_ogc_api_info():
    client = AsyncMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "links": [
            {"rel": "tilesets", "href": "http://tiles.url"},
            {"rel": "data", "href": "http://api.url/collections"}
        ]
    }
    mock_response.raise_for_status = MagicMock()
    client.get.return_value = mock_response

    result = await fetch_ogc_api_info(client, "http://api.url")

    client.get.assert_called_once_with("http://api.url?f=json", timeout=10)
    assert result == {
        "tiles_url": "http://tiles.url",
        "collections_url": "http://api.url/collections"
    }

@pytest.mark.asyncio
async def test_pdok_fetch_ogc_api_info_error():
    client = AsyncMock(spec=httpx.AsyncClient)
    client.get.side_effect = Exception("Network Error")

    result = await fetch_ogc_api_info(client, "http://api.url")

    assert result == {"tiles_url": None, "collections_url": None}
