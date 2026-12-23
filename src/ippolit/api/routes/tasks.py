"""API routes for tasks (to-dos with tags, planned, due and completion dates) and their tags."""

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Response

from ...database import tasks_db_manager
from ...models import Task
from ...schemas.tasks import TagCreate, TagList, TagRead, TaskComplete, TaskCreate, TaskList, TaskRead, TaskUpdate
from ...services.task_service import TaskError, TaskService, is_overdue

router = APIRouter(prefix="/tasks", tags=["Tasks"])


def _read(task: Task) -> TaskRead:
    return TaskRead(
        id=task.id, title=task.title, notes=task.notes, tags=[t.name for t in task.tags],
        planned_date=task.planned_date, due_date=task.due_date, completed_date=task.completed_date,
        done=task.completed_date is not None, overdue=is_overdue(task),
        created_at=task.created_at, updated_at=task.updated_at,
    )


def _error(e: TaskError) -> HTTPException:
    return HTTPException(status_code=404 if str(e).startswith("no ") else 400, detail=str(e))


@router.get("/", response_model=TaskList)
async def list_tasks(
    status: str = Query("open", description="open, done or all"),
    tag: List[str] = Query([], description="Tag names (repeat for several)"),
    tag_mode: str = Query("any", description="any: one of the tags is enough; all: every tag"),
    untagged: bool = Query(False, description="Also (or with no tag given: only) tasks without a tag"),
    date_field: Optional[str] = Query(None, description="planned, due, completed or planned_or_due: the date start/end apply to"),
    start: Optional[date] = Query(None, description="First day (inclusive)"),
    end: Optional[date] = Query(None, description="Last day (inclusive)"),
    without_date: bool = Query(False, description="Also keep the tasks that have no such date"),
    overdue: bool = Query(False, description="Only open tasks whose due date has passed"),
    q: Optional[str] = Query(None, description="Text in title or notes"),
    sort: str = Query("auto", description="auto, planned, due, completed, created or title"),
) -> TaskList:
    """Tasks matching all filters. Sort auto: open tasks by their planned or due date (whichever is
    first, no date last), then done tasks by completion date, newest first."""
    with tasks_db_manager.session_factory() as db:
        try:
            tasks = TaskService(db).search(
                status=status, tags=tag, tag_mode=tag_mode, untagged=untagged, date_field=date_field,
                start=start, end=end, without_date=without_date, text=q, sort=sort)
        except TaskError as e:
            raise _error(e)
        result = [_read(t) for t in tasks if not overdue or is_overdue(t)]
    return TaskList(tasks=result, total=len(result))


@router.post("/", response_model=TaskRead, status_code=201)
async def create_task(body: TaskCreate) -> TaskRead:
    """Create a task; tags that don't exist yet are created."""
    with tasks_db_manager.session_factory() as db:
        return _read(TaskService(db).create(**body.model_dump()))


@router.get("/tags", response_model=TagList)
async def list_tags() -> TagList:
    """All tags with how many tasks use them."""
    with tasks_db_manager.session_factory() as db:
        return TagList(tags=[TagRead(**t) for t in TaskService(db).tags()])


@router.post("/tags", response_model=TagRead, status_code=201)
async def create_tag(body: TagCreate) -> TagRead:
    with tasks_db_manager.session_factory() as db:
        try:
            tag = TaskService(db).add_tag(body.name, body.color)
        except TaskError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return TagRead(id=tag.id, name=tag.name, color=tag.color)


@router.delete("/tags/{name}")
async def delete_tag(name: str) -> dict:
    """Delete a tag; the tasks that had it stay, without it."""
    with tasks_db_manager.session_factory() as db:
        try:
            used = TaskService(db).delete_tag(name)
        except TaskError as e:
            raise _error(e)
    return {"deleted": name, "removed_from_tasks": used}


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(task_id: int) -> TaskRead:
    with tasks_db_manager.session_factory() as db:
        try:
            return _read(TaskService(db).get(task_id))
        except TaskError as e:
            raise _error(e)


@router.patch("/{task_id}", response_model=TaskRead)
async def update_task(task_id: int, body: TaskUpdate) -> TaskRead:
    """Change only the fields sent; null clears a date or the notes, tags replaces all tags."""
    with tasks_db_manager.session_factory() as db:
        try:
            return _read(TaskService(db).update(task_id, body.model_dump(exclude_unset=True)))
        except TaskError as e:
            raise _error(e)


@router.post("/{task_id}/complete", response_model=TaskRead)
async def complete_task(task_id: int, body: Optional[TaskComplete] = None) -> TaskRead:
    """Mark a task done, today or on the given day."""
    with tasks_db_manager.session_factory() as db:
        try:
            return _read(TaskService(db).complete(task_id, body.completed_date if body else None))
        except TaskError as e:
            raise _error(e)


@router.post("/{task_id}/reopen", response_model=TaskRead)
async def reopen_task(task_id: int) -> TaskRead:
    """Mark a done task open again (removes the completion date)."""
    with tasks_db_manager.session_factory() as db:
        try:
            return _read(TaskService(db).reopen(task_id))
        except TaskError as e:
            raise _error(e)


@router.delete("/{task_id}", status_code=204)
async def delete_task(task_id: int) -> Response:
    with tasks_db_manager.session_factory() as db:
        try:
            TaskService(db).delete(task_id)
        except TaskError as e:
            raise _error(e)
    return Response(status_code=204)
