from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.context import TenantCtx
from app.core.pagination import Page
from app.core.permissions import OrgPerm
from app.modules.auth.deps import DbSession, require_org_perm
from app.modules.evals import service
from app.modules.evals.schemas import (
    CaseIn,
    CaseOut,
    DatasetCreate,
    DatasetOut,
    RunComparison,
    RunConfig,
    RunDetail,
    RunOut,
)

router = APIRouter(prefix="/evals", tags=["evaluation"])
Reader = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.EVALS_READ))]
Manager = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.EVALS_MANAGE))]


@router.get("/datasets", response_model=list[DatasetOut])
async def list_datasets(ctx: Reader, session: DbSession) -> list[DatasetOut]:
    return await service.list_datasets(session, ctx)


@router.post("/datasets", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def create_dataset(body: DatasetCreate, ctx: Manager, session: DbSession) -> DatasetOut:
    return await service.create_dataset(session, ctx, body)


@router.get("/datasets/{dataset_id}", response_model=DatasetOut)
async def get_dataset(dataset_id: uuid.UUID, ctx: Reader, session: DbSession) -> DatasetOut:
    return await service.get_dataset(session, ctx, dataset_id)


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dataset(dataset_id: uuid.UUID, ctx: Manager, session: DbSession) -> None:
    await service.delete_dataset(session, ctx, dataset_id)


@router.get("/datasets/{dataset_id}/cases", response_model=list[CaseOut])
async def list_cases(dataset_id: uuid.UUID, ctx: Reader, session: DbSession) -> list[object]:
    return list(await service.list_cases(session, ctx, dataset_id))


@router.post("/datasets/{dataset_id}/cases", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def add_cases(dataset_id: uuid.UUID, body: list[CaseIn], ctx: Manager, session: DbSession) -> DatasetOut:
    return await service.add_cases(session, ctx, dataset_id, body)


@router.delete("/datasets/{dataset_id}/cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_case(dataset_id: uuid.UUID, case_id: uuid.UUID, ctx: Manager, session: DbSession) -> None:
    await service.delete_case(session, ctx, dataset_id, case_id)


@router.post("/datasets/{dataset_id}/runs", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
async def start_run(dataset_id: uuid.UUID, body: RunConfig, ctx: Manager, session: DbSession) -> RunOut:
    """Queue an evaluation run; poll GET /evals/runs/{id} for status and metrics."""
    return await service.start_run(session, ctx, dataset_id, body)


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    ctx: Reader,
    session: DbSession,
    dataset_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[RunOut]:
    items, nxt = await service.list_runs(session, ctx, dataset_id, limit=limit, cursor=cursor)
    return Page(items=items, next_cursor=nxt)


@router.get("/runs/compare", response_model=RunComparison)
async def compare(
    ctx: Reader, session: DbSession, base: Annotated[uuid.UUID, Query()], run: Annotated[uuid.UUID, Query()]
) -> RunComparison:
    return await service.compare_runs(session, ctx, base, run)


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, ctx: Reader, session: DbSession) -> RunDetail:
    return await service.get_run(session, ctx, run_id)
