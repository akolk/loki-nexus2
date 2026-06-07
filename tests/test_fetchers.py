import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx
from backend.jobs.fetchers.cbs import fetch_endpoint_metadata
from backend.jobs.fetchers.pdok import fetch_ogc_api_info, fetch_collections_metadata

@pytest.mark.asyncio
async def test_fetch_endpoint_metadata():
    client = AsyncMock(spec=httpx.AsyncClient)

    mock_response = MagicMock()
    mock_response.json.return_value = {"value": ["cat1", "cat2"]}
    client.get.return_value = mock_response

    result = await fetch_endpoint_metadata("test-identifier", client)

    assert result is not None
    assert result["categories"] == ["cat1", "cat2"]
    assert result["url"] == "https://opendata.cbs.nl/ODataApi/odata/test-identifier"
    client.get.assert_called_once_with("https://opendata.cbs.nl/ODataApi/odata/test-identifier", timeout=15.0)

@pytest.mark.asyncio
async def test_fetch_ogc_api_info():
    client = AsyncMock(spec=httpx.AsyncClient)

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "links": [
            {"href": "http://tiles", "rel": "tilesets"},
            {"href": "http://collections", "rel": "data"}
        ]
    }
    client.get.return_value = mock_response

    result = await fetch_ogc_api_info("http://api", client)

    assert result["tiles_url"] == "http://tiles"
    assert result["collections_url"] == "http://collections"
    client.get.assert_called_once_with("http://api?f=json", timeout=10.0)

@pytest.mark.asyncio
async def test_fetch_collections_metadata():
    client = AsyncMock(spec=httpx.AsyncClient)

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "collections": [
            {
                "id": "c1",
                "title": "Coll 1",
                "description": "Desc 1",
                "keywords": ["kw1", {"keyword": "kw2"}],
                "links": [
                    {"href": "http://features", "rel": "items"}
                ]
            }
        ]
    }
    client.get.return_value = mock_response

    result = await fetch_collections_metadata("http://cols", client)

    assert len(result) == 1
    assert result[0]["id"] == "c1"
    assert result[0]["title"] == "Coll 1"
    assert result[0]["description"] == "Desc 1"
    assert result[0]["keywords"] == ["kw1", "kw2"]
    assert result[0]["features_url"] == "http://features"
    client.get.assert_called_once_with("http://cols?f=json", timeout=15.0)
