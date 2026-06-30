import pytest
from unittest.mock import AsyncMock, patch

from backend.jobs.fetchers.cbs import fetch_cbs_metadata
from backend.jobs.fetchers.pdok import fetch_pdok_metadata


@pytest.mark.asyncio
async def test_fetch_cbs_metadata():
    with patch("backend.jobs.fetchers.cbs.requests.get") as mock_get:
        mock_get.return_value.json.return_value = {"value": []}

        with patch("backend.jobs.fetchers.cbs.get_metadata_session"):
            result = await fetch_cbs_metadata()
            assert "CBS metadata sync completed" in result


@pytest.mark.asyncio
async def test_fetch_pdok_metadata():
    with patch("backend.jobs.fetchers.pdok.requests.get") as mock_get:
        mock_get.return_value.json.return_value = {"apis": []}

        with patch("backend.jobs.fetchers.pdok.get_metadata_session"):
            result = await fetch_pdok_metadata()
            assert "PDOK metadata sync completed" in result
