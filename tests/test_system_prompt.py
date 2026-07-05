import pytest
from backend.agents.chat import sys_prompt


def test_sys_prompt_contains_dutch_requirement():
    prompt = sys_prompt("test user", "test memory")
    assert "Always respond in Dutch" in prompt


def test_sys_prompt_contains_result_variable_requirement():
    prompt = sys_prompt("test user", "test memory")
    assert "Important output constraint: You must assign the final output directly to the `result` variable" in prompt
