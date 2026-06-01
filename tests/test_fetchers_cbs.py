import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from backend.jobs.fetchers.cbs import fetch_endpoint_metadata, fetch_cbs_metadata, get_or_create_cbs_source
from backend.models_metadata import MetadataSource, MetadataEndpoint
from sqlmodel import Session, create_engine, SQLModel
import httpx
import os

engine = create_engine("sqlite:///:memory:")
SQLModel.metadata.create_all(engine)

@pytest.fixture
def db_session():
    with Session(engine) as session:
        yield session

@pytest.mark.asyncio
async def test_fetch_endpoint_metadata():
    client = MagicMock(spec=httpx.AsyncClient)
    mock_response = MagicMock()
    # Updated to reflect realistic data format expected by typical json parsing, e.g. [{"name": "cat1"}, ...]
    mock_response.json.return_value = {"value": [{"name": "cat1"}, {"name": "cat2"}]}
    client.get = AsyncMock(return_value=mock_response)

    result = await fetch_endpoint_metadata(client, "test_id")
    assert result is not None
    assert result["url"] == "https://opendata.cbs.nl/ODataApi/odata/test_id"
    assert result["categories"] == [{"name": "cat1"}, {"name": "cat2"}]
    client.get.assert_called_once()

def test_get_or_create_cbs_source(db_session):
    source = get_or_create_cbs_source(db_session)
    assert source.name == "CBS"
    assert source.source_type == "cbs"

    source2 = get_or_create_cbs_source(db_session)
    assert source.id == source2.id

@pytest.mark.asyncio
@patch("backend.jobs.fetchers.cbs.get_metadata_session")
@patch("backend.jobs.fetchers.cbs.httpx.AsyncClient")
@patch("backend.jobs.fetchers.cbs.generate_embedding")
async def test_fetch_cbs_metadata(mock_generate_embedding, mock_async_client, mock_get_session, db_session):
    mock_get_session.return_value = db_session
    mock_client_instance = MagicMock()
    mock_async_client.return_value.__aenter__.return_value = mock_client_instance

    mock_response_main = MagicMock()
    mock_response_main.json.return_value = {
        "value": [
            {
                "Identifier": "id1",
                "Title": "Test Title",
                "Description": "Test Desc",
                "Frequency": "Yearly",
                "Keywords": "test, keyword"
            }
        ]
    }

    mock_response_endpoint = MagicMock()
    mock_response_endpoint.json.return_value = {"value": [{"name": "cat1"}]}

    # Return different mock responses based on url
    async def side_effect_get(url, *args, **kwargs):
        if url == "https://datasets.cbs.nl/odata/v1/Datasets":
            return mock_response_main
        return mock_response_endpoint

    mock_client_instance.get.side_effect = side_effect_get
    mock_generate_embedding.return_value = [0.1] * 1536

    result = await fetch_cbs_metadata()
    assert "CBS metadata sync completed" in result

    from sqlmodel import select
    endpoints = db_session.exec(select(MetadataEndpoint)).all()
    assert len(endpoints) == 1
    assert endpoints[0].title == "Test Title"
