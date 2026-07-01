import logging
import httpx
from typing import List, Dict, Any, Optional
from backend.database_metadata import get_metadata_session
from backend.models_metadata import MetadataSource, MetadataEndpoint
from backend.jobs.embeddings import generate_embeddings_batch

logger = logging.getLogger(__name__)

PDOK_INDEX_URL = "https://api.pdok.nl/index.json"


async def fetch_ogc_api_info(client: httpx.AsyncClient, api_url: str) -> Dict[str, Any]:
    """Fetch OGC API info to find tileserver and collections URLs."""
    result = {"tiles_url": None, "collections_url": None}

    try:
        response = await client.get(f"{api_url}?f=json", timeout=10.0)
        response.raise_for_status()
        data = response.json()

        for link in data.get("links", []):
            href = link.get("href", "")
            rel = link.get("rel", "")

            if "tilesets" in rel.lower() or "tile" in rel.lower():
                result["tiles_url"] = href
            if href.endswith("/collections") or "collections" in rel:
                if "collections" not in href or href.endswith("/collections"):
                    result["collections_url"] = href

    except Exception as e:
        logger.warning(f"Error fetching OGC API info from {api_url}: {e}")

    return result


async def fetch_collections_metadata(client: httpx.AsyncClient, collections_url: str) -> List[Dict[str, Any]]:
    """Fetch metadata for all collections in an OGC API endpoint."""
    collections = []

    try:
        response = await client.get(f"{collections_url}?f=json", timeout=15.0)
        response.raise_for_status()
        data = response.json()

        for coll in data.get("collections", []):
            coll_id = coll.get("id", "")
            coll_title = coll.get("title", "")
            coll_desc = coll.get("description", "")
            coll_keywords = coll.get("keywords", [])

            processed_keywords = []
            for kw in coll_keywords:
                if isinstance(kw, dict):
                    processed_keywords.append(kw.get("keyword", ""))
                elif isinstance(kw, str):
                    processed_keywords.append(kw)

            collection_item = {
                "id": coll_id,
                "title": coll_title or coll_id,
                "description": coll_desc,
                "keywords": processed_keywords
            }

            for link in coll.get("links", []):
                href = link.get("href", "")
                rel = link.get("rel", "")

                if "features" in rel or "items" in rel:
                    collection_item["features_url"] = href
                    break

            collections.append(collection_item)

    except Exception as e:
        logger.warning(f"Error fetching collections from {collections_url}: {e}")

    return collections


def get_or_create_pdok_source(session) -> MetadataSource:
    """Get or create the PDOK metadata source."""
    from sqlmodel import select

    source = session.exec(
        select(MetadataSource).where(MetadataSource.source_type == "pdok")
    ).first()

    if not source:
        source = MetadataSource(
            name="PDOK",
            base_url="https://api.pdok.nl",
            source_type="pdok",
            description="Publieke Dienstverlening op de Kaart - Dutch geospatial data API"
        )
        session.add(source)
        session.commit()
        session.refresh(source)

    return source


async def fetch_pdok_metadata() -> str:
    """
    Fetch metadata from PDOK index and store in database.
    Returns a summary of the operation.
    """
    session = get_metadata_session()
    from sqlmodel import select

    try:
        logger.info(f"Fetching PDOK metadata from {PDOK_INDEX_URL}")

        async with httpx.AsyncClient() as client:
            response = await client.get(PDOK_INDEX_URL, timeout=30.0)
            response.raise_for_status()

            data = response.json()

            source = get_or_create_pdok_source(session)

            # Pre-fetch existing endpoints
            existing_endpoints = session.exec(
                select(MetadataEndpoint).where(MetadataEndpoint.source_id == source.id)
            ).all()
            endpoint_map = {ep.endpoint_url: ep for ep in existing_endpoints}

            endpoints_added = 0
            endpoints_updated = 0

            collections_data = data.get("apis", [])

            # Phase 1: Collect endpoints and texts for embedding batch
            endpoints_to_process = []
            texts_to_embed = []

            for api in collections_data:
                try:
                    title = api.get("title", "")
                    description = api.get("description", "")

                    api_url = None
                    if "links" in api:
                        for link in api["links"]:
                            if link.get("rel") == "root":
                                api_url = link.get("href")
                                break

                    if not api_url:
                        continue

                    logger.info(f"Processing PDOK API: {title}")

                    api_info = await fetch_ogc_api_info(client, api_url)
                    collections_url = api_info.get("collections_url")

                    keywords = api.get("keywords", [])
                    processed_keywords = []
                    for kw in keywords:
                        if isinstance(kw, dict):
                            processed_keywords.append(kw.get("keyword", ""))
                        elif isinstance(kw, str):
                            processed_keywords.append(kw)

                    keywords_str = ", ".join(processed_keywords) if processed_keywords else ""
                    embedding_text = f"{title}: {description}"
                    if keywords_str:
                        embedding_text += f" Keywords: {keywords_str}"

                    endpoints_to_process.append({
                        "type": "api",
                        "title": title,
                        "description": description,
                        "api_url": api_url,
                        "api_info": api_info,
                        "collections_url": collections_url,
                        "keywords": processed_keywords,
                        "embedding_index": len(texts_to_embed)
                    })
                    texts_to_embed.append(embedding_text)

                    if collections_url:
                        colls = await fetch_collections_metadata(client, collections_url)
                        logger.info(f"Found {len(colls)} collections for {title}")

                        for coll in colls:
                            coll_url = coll.get("features_url", "")
                            if not coll_url:
                                continue

                            coll_id = coll.get("id", "")
                            coll_title = coll.get("title", "")
                            coll_desc = coll.get("description", "")

                            coll_keywords = coll.get("keywords", [])
                            coll_keywords_str = ", ".join(coll_keywords) if coll_keywords else ""
                            coll_embedding_text = f"{coll_title}: {coll_desc}"
                            if coll_keywords_str:
                                coll_embedding_text += f" Keywords: {coll_keywords_str}"

                            parent_title = title.replace(" (OGC API)", "").replace("OGC API", "").strip()
                            full_title = f"{parent_title} - {coll_title}"

                            endpoints_to_process.append({
                                "type": "collection",
                                "title": full_title,
                                "description": coll_desc,
                                "api_url": coll_url,
                                "api_info": api_info,
                                "collection_id": coll_id,
                                "parent_endpoint": api_url,
                                "keywords": coll_keywords,
                                "embedding_index": len(texts_to_embed)
                            })
                            texts_to_embed.append(coll_embedding_text)
                except Exception as e:
                    logger.warning(f"Error processing API {title}: {e}")
                    continue

            # Phase 2: Batch process embeddings
            embeddings = []
            if texts_to_embed:
                logger.info(f"Generating embeddings for {len(texts_to_embed)} texts")
                embeddings = await generate_embeddings_batch(texts_to_embed)

            # Phase 3: Update database
            for item in endpoints_to_process:
                try:
                    idx = item["embedding_index"]
                    embedding = embeddings[idx] if idx < len(embeddings) else None

                    api_url = item["api_url"]
                    existing = endpoint_map.get(api_url)

                    if item["type"] == "api":
                        extra_data = {
                            "tiles_url": item["api_info"].get("tiles_url"),
                            "collections_url": item["collections_url"],
                            "keywords": item["keywords"],
                            "collections": []
                        }

                        if existing:
                            existing.title = item["title"]
                            existing.description = item["description"]
                            existing.embedding = embedding
                            existing.api_type = "OGC API"
                            existing.set_extra_metadata(extra_data)
                            endpoints_updated += 1
                        else:
                            endpoint = MetadataEndpoint(
                                source_id=source.id,
                                endpoint_url=api_url,
                                title=item["title"],
                                description=item["description"],
                                api_type="OGC API",
                                embedding=embedding
                            )
                            endpoint.set_extra_metadata(extra_data)
                            session.add(endpoint)
                            endpoint_map[api_url] = endpoint
                            endpoints_added += 1

                    elif item["type"] == "collection":
                        coll_extra = {
                            "parent_endpoint": item["parent_endpoint"],
                            "collection_id": item["collection_id"],
                            "tiles_url": item["api_info"].get("tiles_url"),
                            "keywords": item["keywords"]
                        }

                        if existing:
                            existing.title = item["title"]
                            existing.description = item["description"]
                            existing.embedding = embedding
                            existing.api_type = "OGC API Collection"
                            existing.set_extra_metadata(coll_extra)
                            endpoints_updated += 1
                        else:
                            coll_endpoint = MetadataEndpoint(
                                source_id=source.id,
                                endpoint_url=api_url,
                                title=item["title"],
                                description=item["description"],
                                api_type="OGC API Collection",
                                embedding=embedding
                            )
                            coll_endpoint.set_extra_metadata(coll_extra)
                            session.add(coll_endpoint)
                            endpoint_map[api_url] = coll_endpoint
                            endpoints_added += 1

                except Exception as e:
                    logger.warning(f"Error processing item {item.get('title')}: {e}")
                    continue

            session.commit()

            result = f"PDOK metadata sync completed: {endpoints_added} added, {endpoints_updated} updated"
            logger.info(result)
            return result

    except Exception as e:
        logger.error(f"Error fetching PDOK metadata: {e}")
        raise
    finally:
        session.close()
