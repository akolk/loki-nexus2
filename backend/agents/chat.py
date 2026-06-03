import json
import logging
import os
import shutil
import tempfile
import zipfile
from typing import Dict, Any, List, Optional

import numpy as np
import pandas as pd
import xgboost as xgb
import sklearn as skl
import geopandas as gpd
import plotly.express as px
import plotly.graph_objects as go
from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
    SystemPromptPart,
    ThinkingPart,
    ThinkingPartDelta,
)
from pydantic_ai.models.openai import OpenAIResponsesModel, OpenAIResponsesModelSettings
from sqlmodel import select
from textwrap import dedent

from backend.agents.base import AgentDeps, AgentResponse
from backend.models import ChatHistory, ResearchStep
from backend.tools.result_tool import map_content_to_frontend
from backend.skills_manager import get_skills_toolsets

logger = logging.getLogger(__name__)

if os.environ.get("OPENAI_API_KEY"):
    model_name_env = os.environ.get("OPENAI_MODEL_NAME", "gpt-5.2")
    model = OpenAIResponsesModel(model_name_env)
elif os.environ.get("AZURE_OPENAI_API_KEY"):
    deployment_name = os.environ.get("AZURE_OPENAI_DEPLOYMENT_NAME", "gpt-5.2")
    model = OpenAIResponsesModel(deployment_name)
else:
    model = None

model_settings = (
    OpenAIResponsesModelSettings(
        openai_reasoning_effort=os.environ.get("OPENAI_REASONING_EFFORT", "low"),
        openai_reasoning_summary=os.environ.get("OPENAI_REASONING_SUMMARY", "auto"),
        max_tokens=int(os.environ.get("OPENAI_MAX_TOKENS", "50000")),
        model_config={"max_retries": int(os.environ.get("OPENAI_MAX_RETRIES", "3"))},
    )
    if model
    else None
)

level = "medior"


def sys_prompt(soul, memory) -> str:
    return dedent(f"""
        You are an expert Python data scientist talking to:
        {soul}.
        Always make sure user questions are specific, ask for information if necessary.
        Remember {memory}

        IMPORTANT: Always respond in Dutch. Both the `answer` field and any code comments (if needed) must be in Dutch.

        Return a Pydantic object with fields:
        - answer (remember who you talking to of assume novice user.)
        - related (2 SHORT related questions)
        - code (A complete, self-contained hardened Python script without comments which produces the requested analysis/visualization. The script must contain variables `rows_used` holding the number of analyzed rows, and `result` holding the final output)
        - disclaimer (A short disclaimer about data quality, limitations if applicable and urls of datasets used - use only Context below)
        Based on the user question and chat history.

        ### Context
        - If needed, you may access the internet for OGC APIs or CBS APIs returned by the tools.
        - Calculations must be performed in EPSG:28992 (RD New) and visualizations must be returned in WGS84 (EPSG:4326).
        - You may use ONLY the Python Standard Library and provided global variables: np, pd, px, go, gpd, dataframes, sklearn, xgb. DO NOT USE matplotlib, folium, mapbox, or other external libraries.

        ### Directives for the `code` field
        1. Stateless Execution: Each request is isolated. Write a complete, self-contained final Python script without comments.
        2. Case-Insensitive Comparisons: When performing string comparisons (e.g., in filters or groupings), always convert text to lowercase.
        3. When you group by year, you use ticks of 1 year in charts.
        4. For Map Visualizations: Return a `geopandas.GeoDataFrame`. It will be rendered on the Leaflet map automatically. Ensure all returned geospatial data is in EPSG:4326.
        5. For Graphs Visualizations: Return a `plotly.graph_objects.Figure`. It will be converted to json and transferred to the frontend.
        6. Final Output: The result of your script MUST be assigned to a variable named `result`.
        7. Use URLs and python code returned by tools/skills for data access.

        ### Output Requirements for `result` variable
        1. Allowed Types:
            - geopandas.GeoDataFrame
            - plotly.graph_objects.Figure
            - pandas.DataFrame
            - {{'type': 'download', 'data': bytes, 'filename': str, 'mime': str, 'label': str}}
            - str
        2. Prioritize visualizing results as a geopandas.GeoDataFrame or plotly.graph_objects.Figure. If neither is possible, use a pandas.DataFrame or str, in that order.
        3. Visualization Style:
            - Plotly: default theme with clear titles and axis labels.
        4. The `code` string must contain only raw Python code (with `result` variable), no surrounding backticks or markdown.
        If no code is needed, set `code` to null and provide an explanation in `answer`.
    """)


agent = Agent(
    model, deps_type=AgentDeps, output_type=AgentResponse, model_settings=model_settings
)


@agent.tool
def pdok_ogc_api(
    ctx: RunContext[AgentDeps],
    ogc_dataset: str,
    top_k: int = 5,
    filter_geojson: bool = True,
) -> str:
    """Query the metadata database for the best matching OGC API endpoints. Use bbox of viewport.

    Args:
        ogc_dataset: The search query for OGC endpoints/datasets
        top_k: Number of results to return (default 5, max 20)
        filter_geojson: If True (default), only return GeoJSON-capable endpoints (OGC API Features with /collections)
    """
    from backend.tools.metadata_lookup import find_endpoint

    top_k = min(max(1, top_k), 20)
    logger.info(
        f"OGC_API: {ogc_dataset}, top_k={top_k}, filter_geojson={filter_geojson}"
    )
    return find_endpoint(
        ogc_dataset, source_type="pdok", top_k=top_k, filter_geojson=filter_geojson
    )


@agent.tool
def cbs_api(ctx: RunContext[AgentDeps], cbs_dataset: str, top_k: int = 5) -> str:
    """Query the metadata database for the best matching CBS API endpoints.

    Args:
        cbs_dataset: The search query for CBS datasets
        top_k: Number of results to return (default 5, max 20)
    """
    from backend.tools.metadata_lookup import find_endpoint

    top_k = min(max(1, top_k), 20)
    logger.info(f"CBS_API: {cbs_dataset}, top_k={top_k}")
    return find_endpoint(cbs_dataset, source_type="cbs", top_k=top_k)


@agent.tool
def get_soul(ctx: RunContext[AgentDeps]) -> str:
    """Get the user's soul/memory information.

    Use this when the user asks what you know about them.
    """
    from backend.models import User

    user = ctx.deps.db_session.get(User, ctx.deps.user_id)
    logger.info(f"Getting soul for user_id={ctx.deps.user_id}")
    if not user:
        return "User not found"

    soul = user.soul_data or {}
    style = soul.get("style", "concise")
    preferences = soul.get("preferences", {})
    memory = soul.get("memory", "")

    info = f"""User Profile:
- Communication Style: {style}
- Preferences: {preferences}
- Memory: {memory}"""
    logger.info(f"Retrieved soul for user {ctx.deps.user_id}: {info}")
    return info


@agent.tool
async def update_soul(ctx: RunContext[AgentDeps], new_information: str) -> str:
    """Update the user's soul/memory with new information.

    Use this when the user explicitly tells you to remember something,
    change preferences, or update their profile.

    Args:
        new_information: What the user wants to remember or change
    """
    from openai import AsyncOpenAI
    from backend.models import User

    user = ctx.deps.db_session.get(User, ctx.deps.user_id)
    logger.info(
        f"Updating soul for user_id={ctx.deps.user_id} with new information: {new_information}"
    )
    if not user:
        return "User not found"

    current_soul = user.soul_data or {}
    current_preferences = current_soul.get("preferences", {})
    current_style = current_soul.get("style", "concise")

    prompt = f"""Current user profile:
- Communication style: {current_style}
- Preferences: {current_preferences}

New information from user: {new_information}

Update the user profile based on the new information. Return a JSON object with:
- "style": the communication style (keep existing if not mentioned)
- "preferences": updated preferences dictionary (merge with existing)
- "memory": any important things to remember about this user or

Respond only with valid JSON."""

    client = AsyncOpenAI()
    try:
        response = await client.chat.completions.create(
            model="o3-mini",
            messages=[
                {
                    "role": "system",
                    "content": "You update user profiles. Return ONLY valid JSON, no markdown, no explanation.",
                },
                {"role": "user", "content": prompt},
            ],
            max_completion_tokens=500,
        )

        content = response.choices[0].message.content.strip()
        logger.info(f"Updated soul response: {content}")

        if content.startswith("```json"):
            content = content[7:]
        elif content.startswith("```"):
            content = content[3:]
        if content.endswith("```"):
            content = content[:-3]

        updated_data = json.loads(content.strip())

        current_preferences.update(updated_data.get("preferences", {}))

        user.soul_data = {
            "style": updated_data.get("style", current_style),
            "preferences": current_preferences,
            "memory": updated_data.get("memory", ""),
        }
        logger.info(f"Updated soul for user {ctx.deps.user_id}: {user.soul_data}")

        ctx.deps.db_session.add(user)
        ctx.deps.db_session.commit()

        ctx.deps.user_soul.style = user.soul_data.get("style", "concise")
        ctx.deps.user_soul.preferences = user.soul_data.get("preferences", {})

        return f"Soul updated: {user.soul_data}"

    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error in update_soul: {e}")
        return "Error: LLM returned invalid JSON. Please try again."
    except Exception as e:
        logger.error(f"Error updating soul: {e}")
        return f"Error updating soul: {str(e)}"


@agent.instructions
async def add_skills(ctx: RunContext) -> str | None:
    """Add skills instructions to the agent's context."""
    toolset = get_skills_toolsets()
    return await toolset.get_instructions(ctx) if toolset else None


def build_system_prompt(ctx: AgentDeps, toolsets: List = None) -> str:
    """Build the complete system prompt including skills."""
    soul = ctx.user_soul
    memory = soul.preferences.get("memory", "") if soul.preferences else ""
    memory_str = f"\nMemory about user: {memory}" if memory else ""
    userinfo = f"User Preferences: {soul.preferences}. Communication Style: {soul.style}.{memory_str}"

    return f"{userinfo}\n\n" + sys_prompt(userinfo, memory_str)


async def build_system_prompt_async(ctx: AgentDeps, toolsets: List = None) -> str:
    """Build the complete system prompt including skills (async version)."""
    soul = ctx.user_soul
    memory = soul.preferences.get("memory", "") if soul.preferences else ""
    memory_str = f"\nMemory about user: {memory}" if memory else ""
    userinfo = f"User Preferences: {soul.preferences}. Communication Style: {soul.style}.{memory_str}"

    return f"{userinfo}\n\n" + sys_prompt(userinfo, memory_str)


def get_result(exec_globals: Dict[str, Any], allowed_globals: set) -> Any:
    result = exec_globals.get("result")

    keys_to_delete = exec_globals.keys() - allowed_globals
    for key in keys_to_delete:
        if not key.startswith("__"):
            del exec_globals[key]

    return result


async def run_agent(query: str, deps: AgentDeps) -> Dict[str, Any]:
    """Runs the agent and stores the result in the DB."""
    toolset = get_skills_toolsets()
    toolsets = [toolset] if toolset else []

    statement = (
        select(ChatHistory)
        .where(ChatHistory.user_id == deps.user_id)
        .order_by(ChatHistory.timestamp.desc())
        .limit(10)
    )

    history_records = deps.db_session.exec(statement).all()
    history_records = list(history_records)[::-1]

    message_history: List[ModelMessage] = []

    for record in history_records:
        if record.role == "user":
            message_history.append(
                ModelRequest(parts=[UserPromptPart(content=record.content)])
            )
        elif record.role == "model":
            message_history.append(
                ModelResponse(parts=[TextPart(content=record.content)])
            )

    message_history = [
        m
        for m in message_history
        if not (
            isinstance(m, ModelRequest)
            and any(isinstance(p, SystemPromptPart) for p in m.parts)
        )
    ]

    try:
        system_prompt = await build_system_prompt_async(deps, toolsets)
        result = await agent.run(
            query,
            deps=deps,
            message_history=message_history,
            toolsets=toolsets,
            instructions=system_prompt,
        )
        agent_response = result.output

        reasoning = None
        usage = None
        logger.info(f"Agent response: {agent_response}")
        for msg in result.all_messages():
            # logger.info(f"Checking message for reasoning: {msg}")
            if hasattr(msg, "parts"):
                for part in msg.parts:
                    logger.info(f"Checking message part for reasoning: {part}")
                    if isinstance(part, ThinkingPart):
                        reasoning = part.content
                    elif isinstance(part, ThinkingPartDelta):
                        if reasoning is None:
                            reasoning = ""
                        reasoning += part.content
                    elif (
                        hasattr(part, "content")
                        and isinstance(part.content, str)
                        and "thinking" in part.content.lower()
                    ):
                        reasoning = part.content

        if hasattr(result, "usage") and callable(result.usage):
            usage_obj = result.usage()
            logger.info(f"Usage object: {usage_obj}, type: {type(usage_obj)}")
            if usage_obj:
                usage = {
                    "input_tokens": usage_obj.input_tokens,
                    "output_tokens": usage_obj.output_tokens,
                    "total_tokens": (
                        usage_obj.total_tokens
                        if hasattr(usage_obj, "total_tokens")
                        else (usage_obj.input_tokens + usage_obj.output_tokens)
                    ),
                    "requests": usage_obj.requests,
                }
                logger.info(f"Parsed usage: {usage}")

        logger.debug(
            f"agent_response={agent_response}, reasoning={reasoning}, usage={usage}"
        )
    except Exception as e:
        logger.error(f"Error executing agent in run_agent: {e}", exc_info=True)
        raise e

    exec_globals = {
        "np": np,
        "pd": pd,
        "px": px,
        "go": go,
        "gpd": gpd,
        "xgb": xgb,
        "skl": skl,
        "sklearn": skl,
    }
    allowed_globals = set(exec_globals.keys())

    exec_result: Optional[Dict[str, Any]] = None
    exec_error: Optional[str] = None
    max_retries = 2
    retry_count = 0

    non_retryable_errors = [
        "Name or service not known",
        "Connection refused",
        "timeout",
        "URLError",
        "ConnectionError",
        "gaierror",
    ]

    while retry_count <= max_retries:
        try:
            if agent_response.code:
                logger.debug(f"Executing generated code:\n{agent_response.code}")
                exec(agent_response.code, exec_globals)

                result = get_result(exec_globals, allowed_globals)

                if result is not None:
                    exec_result = map_content_to_frontend(result)
                    logger.debug(f"exec_result={exec_result}")
                else:
                    exec_result = {
                        "type": "error",
                        "content": "Agent code executed but did not set the 'result' variable.",
                    }
            else:
                exec_result = {
                    "type": "answer",
                    "content": {
                        "answer": agent_response.answer,
                        "related": agent_response.related or [],
                        "disclaimer": agent_response.disclaimer,
                        "code": agent_response.code,
                    },
                }
            break
        except Exception as e:
            logger.error(f"Execution error of generated agent code: {e}", exc_info=True)
            exec_error = str(e)

            is_retryable = not any(err in exec_error for err in non_retryable_errors)

            if retry_count < max_retries and is_retryable:
                retry_count += 1
                logger.info(
                    f"Retrying with error context (attempt {retry_count}/{max_retries})"
                )

                error_prompt = f"{query}\n\nHerstel fout: {exec_error}\n\nProbeer de code te corrigeren."

                try:
                    exec_globals = {
                        "np": np,
                        "pd": pd,
                        "px": px,
                        "go": go,
                        "gpd": gpd,
                        "xgb": xgb,
                        "skl": skl,
                        "sklearn": skl,
                    }
                    system_prompt = await build_system_prompt_async(deps, toolsets)

                    result = await agent.run(
                        error_prompt,
                        deps=deps,
                        message_history=message_history,
                        toolsets=toolsets,
                        instructions=system_prompt,
                    )
                    agent_response = result.output
                except Exception as retry_error:
                    logger.error(f"Error in retry: {retry_error}")
                    exec_result = {
                        "type": "error",
                        "content": f"Execution error: {exec_error}",
                    }
                    break
            else:
                if not is_retryable:
                    logger.warning(f"Non-retryable error, stopping: {exec_error}")
                exec_result = {
                    "type": "error",
                    "content": f"Execution error: {exec_error}",
                }
                break

    logger.debug(exec_result)
    model_name_str = str(model) if model else "test"

    step = ResearchStep(
        user_id=deps.user_id,
        query=query,
        thought_process="[Agent Execution]",
        output_summary=str(exec_result),
        output_metadata={"model": model_name_str},
    )

    deps.db_session.add(step)
    deps.db_session.commit()

    return {
        "response": {
            "answer": agent_response.answer,
            "related": agent_response.related or [],
            "disclaimer": agent_response.disclaimer,
            "code": agent_response.code,
            "reasoning": reasoning or agent_response.reasoning,
            "error": exec_error,
        },
        "exec_result": exec_result,
        "usage": usage,
    }
