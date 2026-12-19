"""Jobs as the API answers them: each with its movie, a batch with its children's counts,
and whether a failed job still counts as an issue. A fixed number of queries per list,
never one per row."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict

from sqlalchemy.ext.asyncio import AsyncSession

from marquee.api.schemas.jobs import JobChildren, JobItem, JobSubject
from marquee.db.models import Job
from marquee.jobs import queries


async def job_items(session: AsyncSession, jobs: Sequence[Job]) -> list[JobItem]:
    """Jobs as answers: one query for their movies, one for the children of the batches
    among them, and one for which failed jobs count as issues."""
    found = await queries.subjects(session, jobs)
    children = await queries.children_counts(session, jobs)
    issues = await queries.issue_flags(session, jobs)
    items = []
    for job in jobs:
        counts = children.get(job.id)
        items.append(
            JobItem.model_validate(job).model_copy(
                update={
                    "subject": (
                        JobSubject.model_validate(found[job.id]) if job.id in found else None
                    ),
                    "children": (
                        JobChildren(**asdict(counts), total=counts.total)
                        if counts is not None
                        else None
                    ),
                    "counts_as_issue": job.id in issues,
                }
            )
        )
    return items


async def job_item(session: AsyncSession, job: Job) -> JobItem:
    return (await job_items(session, [job]))[0]
