import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from backend.jobs.fetchers.pdok import fetch_ogc_api_info, fetch_collections_metadata, fetch_pdok_metadata, get_or_create_pdok_source
from backend.models_metadata import MetadataSource, MetadataEndpoint
from sqlmodel import Session, create_engine, SQLModel
import httpx

engine = create_engine("sqlite:///:memory:")
SQLModel.metadata.create_all(engine)

@pytest.fixture
def db_session():
    with Session(engine) as session:
        yield session

@pytest.mark.asyncio
async def test_fetch_ogc_api_info():
    client = MagicMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "links": [
            {"rel": "tilesets", "href": "http://tiles"},
            {"rel": "data", "href": "http://collections"}
        ]
    }
    client.get = AsyncMock(return_value=mock_response)

    result = await fetch_ogc_api_info(client, "http://api")
    assert result["tiles_url"] == "http://tiles"
    assert result["collections_url"] == "http://collections"

@pytest.mark.asyncio
async def test_fetch_collections_metadata():
    client = MagicMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "collections": [
            {
                "id": "c1",
                "title": "T1",
                "description": "D1",
                "keywords": ["k1", {"keyword": "k2"}],
                "links": [{"rel": "items", "href": "http://items"}]
            }
        ]
    }
    client.get = AsyncMock(return_value=mock_response)

    result = await fetch_collections_metadata(client, "http://collections")
    assert len(result) == 1
    assert result[0]["id"] == "c1"
    assert result[0]["keywords"] == ["k1", "k2"]
    assert result[0]["features_url"] == "http://items"

def test_get_or_create_pdok_source(db_session):
    source = get_or_create_pdok_source(db_session)
    assert source.name == "PDOK"
    assert source.source_type == "pdok"

    source2 = get_or_create_pdok_source(db_session)
    assert source.id == source2.id

@pytest.mark.asyncio
@patch("backend.jobs.fetchers.pdok.get_metadata_session")
@patch("backend.jobs.fetchers.pdok.httpx.AsyncClient")
@patch("backend.jobs.fetchers.pdok.generate_embedding")
@patch("backend.jobs.fetchers.pdok.fetch_ogc_api_info")
@patch("backend.jobs.fetchers.pdok.fetch_collections_metadata")
async def test_fetch_pdok_metadata(mock_fetch_colls, mock_fetch_info, mock_generate_embedding, mock_async_client, mock_get_session, db_session):
    mock_get_session.return_value = db_session
    mock_client_instance = MagicMock()
    mock_async_client.return_value.__aenter__.return_value = mock_client_instance

    mock_response_main = MagicMock()
    mock_response_main.json.return_value = {
        "apis": [
            {
                "title": "API 1",
                "description": "Desc 1",
                "links": [{"rel": "root", "href": "http://api1"}],
                "keywords": ["kw1"]
            }
        ]
    }
    mock_client_instance.get = AsyncMock(return_value=mock_response_main)
    mock_generate_embedding.return_value = [0.1] * 1536

    mock_fetch_info.return_value = {"tiles_url": "http://tiles", "collections_url": "http://colls"}
    mock_fetch_colls.return_value = [
        {
            "id": "c1",
            "title": "Coll 1",
            "description": "Desc 1",
            "features_url": "http://features1",
            "keywords": ["k1"]
        }
    ]

    result = await fetch_pdok_metadata()
    assert "PDOK metadata sync completed" in result

    from sqlmodel import select
    endpoints = db_session.exec(select(MetadataEndpoint)).all()
    assert len(endpoints) == 2

    # API Endpoint
    assert endpoints[0].endpoint_url == "http://api1"
    assert endpoints[0].title == "API 1"

    # Collection Endpoint
    assert endpoints[1].endpoint_url == "http://features1"
    assert endpoints[1].title == "API 1 - Coll 1"
