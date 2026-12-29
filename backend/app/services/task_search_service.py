"""PostgreSQL full-text search and safe, structured highlights."""

import re
from uuid import uuid4

from pydantic import BaseModel
from sqlalchemy import func, literal_column

from app.models import Task
from app.schemas import TaskResponse


class HighlightPart(BaseModel):
    text: str
    matched: bool


class TaskSearchHighlight(BaseModel):
    title: list[HighlightPart]
    description: list[HighlightPart] | None = None


class TaskSearchResponse(TaskResponse):
    search_highlight: TaskSearchHighlight | None = None


def _search_expressions(search_text: str):
    language = literal_column("'english'::regconfig")

    # Keep this expression identical to migration b50418340ed4.
    vector = func.to_tsvector(
        language,
        Task.title
        + literal_column("' '")
        + func.coalesce(Task.description, literal_column("''")),
    )
    tsquery = func.plainto_tsquery(language, search_text)
    return language, vector, tsquery


def build_task_search(query, search_text: str):
    """Filter tasks by lexeme matches and order by relevance."""
    _, vector, tsquery = _search_expressions(search_text)
    rank = func.ts_rank(vector, tsquery)

    return (
        query.filter(vector.op("@@")(tsquery))
        .order_by(rank.desc(), Task.id.asc())
    )


def _parts(headline: str, start: str, stop: str) -> list[HighlightPart]:
    """Convert server-generated markers to plain text parts, not HTML."""
    pattern = re.compile(
        re.escape(start) + "(.*?)" + re.escape(stop),
        re.DOTALL,
    )
    result: list[HighlightPart] = []
    position = 0
    for match in pattern.finditer(headline):
        if match.start() > position:
            result.append(HighlightPart(text=headline[position:match.start()], matched=False))
        result.append(HighlightPart(text=match.group(1), matched=True))
        position = match.end()
    if position < len(headline):
        result.append(HighlightPart(text=headline[position:], matched=False))
    return result


def search_task_results(query, search_text: str, limit: int, highlight: bool):
    """Execute ranked search; optionally generate title/description highlights."""
    ranked = build_task_search(query, search_text)
    if not highlight:
        return ranked.limit(limit).all()

    language, _, tsquery = _search_expressions(search_text)
    # Unique markers prevent normal user content from resembling our delimiters.
    nonce = uuid4().hex
    start = f"__fts_start_{nonce}__"
    stop = f"__fts_stop_{nonce}__"
    markers = f"StartSel={start},StopSel={stop}"

    rows = ranked.add_columns(
        func.ts_headline(
            language, Task.title, tsquery, markers + ",HighlightAll=true"
        ).label("title_headline"),
        func.ts_headline(
            language, func.coalesce(Task.description, ""), tsquery,
            markers + ",MaxWords=30,MinWords=10,MaxFragments=1",
        ).label("description_headline"),
    ).limit(limit).all()

    results = []
    for task, title_headline, description_headline in rows:
        title_parts = _parts(title_headline or "", start, stop)
        # Never replace or truncate the original title if the parser altered it.
        if "".join(part.text for part in title_parts) != task.title:
            title_parts = [HighlightPart(text=task.title, matched=False)]

        description_parts = _parts(description_headline or "", start, stop)
        if not any(part.matched for part in description_parts):
            description_parts = None

        results.append(TaskSearchResponse(
            **TaskResponse.model_validate(task).model_dump(),
            search_highlight=TaskSearchHighlight(
                title=title_parts,
                description=description_parts,
            ),
        ))
    return results
