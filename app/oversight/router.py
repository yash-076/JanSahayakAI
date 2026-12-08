"""Admin map, durable RCA runs, and explicit inspection actions."""
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from app.core.db import get_conn
from app.oversight.service import dashboard, enqueue, read_state, update_inspection

router=APIRouter()


class InspectionUpdate(BaseModel):
    status: Literal['requested','scheduled','completed','dismissed']
    authority_level: int=Field(default=2,ge=1,le=3)
    officer: str=Field(min_length=1,max_length=100,pattern=r'\S')
    note: str=Field(min_length=1,max_length=2000,pattern=r'\S')
    scheduled_for: datetime | None=None

    @model_validator(mode='after')
    def valid_date(self):
        if self.status=='scheduled' and not self.scheduled_for:
            raise ValueError('Choose an inspection date when scheduling.')
        if self.scheduled_for and self.scheduled_for.tzinfo is None:
            raise ValueError('Inspection date must include a timezone.')
        return self


@router.get('/admin/operations')
def operations(days:int=Query(0,ge=0,le=3650)):
    with get_conn() as conn:return dashboard(conn,days)


@router.get('/rootcause/periodic')
def periodic(run_id:int | None=Query(None,gt=0)):
    with get_conn() as conn:
        result=read_state(conn,run_id)
        if run_id and not result['run']:raise HTTPException(404,'RCA run not found')
        return result


@router.post('/rootcause/periodic/run',status_code=202)
def queue_analysis():
    with get_conn() as conn:return enqueue(conn)


@router.post('/rootcause/inspections/{inspection_id}')
def inspection(inspection_id:int,payload:InspectionUpdate):
    with get_conn() as conn:
        try:return update_inspection(conn,inspection_id,payload)
        except LookupError as exc:raise HTTPException(404,str(exc)) from exc
