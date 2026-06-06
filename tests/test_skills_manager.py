import os
import pytest
from unittest.mock import patch, MagicMock
from backend.skills_manager import SkillsManager, init_skills_manager, get_skills_manager, get_skills_toolsets


@pytest.fixture
def reset_skills_manager():
    import backend.skills_manager
    backend.skills_manager._skills_manager = None
    yield


@patch("backend.skills_manager.os.path.exists")
@patch("backend.skills_manager.discover_skills")
def test_load_from_directory(mock_discover, mock_exists, reset_skills_manager):
    mock_exists.return_value = True
    mock_discover.return_value = [MagicMock()]

    manager = SkillsManager(skills_dir="/fake/dir")

    mock_exists.assert_called_with("/fake/dir")
    mock_discover.assert_called_once()
    assert manager.get_toolset() is not None


@patch("backend.skills_manager.GitSkillsRegistry")
def test_load_from_registry_http(mock_git_registry, reset_skills_manager):
    mock_instance = MagicMock()
    mock_instance.get_skills.return_value = [MagicMock()]
    mock_git_registry.return_value = mock_instance

    with patch.dict(os.environ, {"SKILLS_REGISTRY": "https://github.com/fake/repo.git"}):
        manager = SkillsManager()

    mock_git_registry.assert_called_once_with(repo_url="https://github.com/fake/repo.git")
    assert manager.get_toolset() is not None


def test_init_skills_manager(reset_skills_manager):
    with patch.dict(os.environ, {"SKILLS_DIR": "/custom/skills"}):
        with patch("backend.skills_manager.SkillsManager") as mock_manager_class:
            mock_manager_class.return_value = MagicMock()
            init_skills_manager()
            mock_manager_class.assert_called_once_with(skills_dir="/custom/skills", refresh_interval=300)
            assert get_skills_manager() is not None


def test_get_skills_toolsets(reset_skills_manager):
    mock_manager = MagicMock()
    mock_manager.get_toolset.return_value = "fake_toolset"

    import backend.skills_manager
    backend.skills_manager._skills_manager = mock_manager

    assert get_skills_toolsets() == "fake_toolset"
