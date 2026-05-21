from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from apps.api.harnessgraph_api.dependencies import get_neo4j_client
from apps.api.harnessgraph_api.schemas.graph import GraphQueryRequest, GraphResponse
from apps.api.harnessgraph_api.schemas.placeholder import PlaceholderResponse
from apps.api.harnessgraph_api.services.neo4j import named_graph_query
from apps.api.harnessgraph_api.services.placeholders import placeholder
from harnessgraph.neo4j_graph import GraphClient, Neo4jUnavailableError

router = APIRouter(prefix="/api/graph", tags=["graph"])


def _mark_deprecated(response: Response) -> None:
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = '</api/search/investigate>; rel="successor-version"'
    response.headers["X-HarnessGraph-Deprecated"] = "use /api/search/investigate for evidence retrieval"


@router.get("", response_model=PlaceholderResponse)
async def graph_status(response: Response) -> PlaceholderResponse:
    _mark_deprecated(response)
    return placeholder("graph")


@router.post("/query", response_model=GraphResponse)
async def query_graph(
    request: GraphQueryRequest,
    response: Response,
    client: GraphClient = Depends(get_neo4j_client),
) -> GraphResponse:
    _mark_deprecated(response)
    try:
        graph = named_graph_query(client=client, name=request.name, repo_id=request.repo_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Neo4jUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    return GraphResponse(**graph.to_dict())
