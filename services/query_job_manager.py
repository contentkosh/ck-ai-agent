import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from common.logger import logger
from configuration.constants import (
    QUERY_CANCEL_REJECTED_LOG,
    QUERY_CANCEL_REQUESTED_LOG,
    QUERY_JOB_CANCELLED_LOG,
    QUERY_JOB_COMPLETED_LOG,
    QUERY_JOB_CREATED_LOG,
    QUERY_JOB_FAILED_LOG,
    QUERY_JOB_STARTED_LOG,
)
from exceptions.query_exception import QueryCancelledException
from services.kb_query_service import ask_question

QUEUED = "queued"
RUNNING = "running"
COMPLETED = "completed"
CANCELLED = "cancelled"
FAILED = "failed"


@dataclass
class QueryJob:
    job_id: str
    query: str
    business_id: str
    course_ids: List[str]
    status: str = QUEUED
    result: Any = None
    error: Optional[str] = None
    # Set by stop_job(); the pipeline checks it between steps and the LLM checks it after every token.
    cancel_event: threading.Event = field(default_factory=threading.Event)
    done_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)


class QueryJobManager:
    """
    Runs each query in a background thread of the API process.

    Jobs share the embedding model and LLM already loaded in this process, so models
    are loaded once instead of once per query. Cancellation is cooperative: stop_job()
    marks the job cancelled and releases the waiting request immediately, while the
    worker thread stops at its next check (at most one generated token later).

    A job is kept only while its request is open: the route calls remove_job() once the
    result has been read, so finished jobs don't pile up in memory. A job_id can be
    reused after that, and /stop on a finished job returns 404.
    """

    def __init__(self):
        self.jobs: Dict[str, QueryJob] = {}
        self.jobs_lock = threading.Lock()

    def create_job(
        self,
        job_id: str,
        query: str,
        business_id: str,
        course_ids: List[str],
    ) -> str:
        job = QueryJob(
            job_id=job_id,
            query=query,
            business_id=business_id,
            course_ids=course_ids,
        )

        with self.jobs_lock:
            if job_id in self.jobs:
                raise ValueError(f"Duplicate job_id: {job_id}")
            self.jobs[job_id] = job

        logger.info(QUERY_JOB_CREATED_LOG, job_id)

        threading.Thread(
            target=self._run_job,
            args=(job,),
            name=f"query-job-{job_id}",
            daemon=True,
        ).start()

        return job_id

    def _run_job(self, job: QueryJob):
        with job.lock:
            if job.status != QUEUED:
                return
            job.status = RUNNING

        logger.info(QUERY_JOB_STARTED_LOG, job.job_id)

        try:
            result = ask_question(
                query=job.query,
                business_id=job.business_id,
                course_ids=job.course_ids,
                job_id=job.job_id,
                cancel_event=job.cancel_event,
            )

        except QueryCancelledException:
            logger.info("Query job worker stopped after cancellation. job_id=%s", job.job_id)

        except Exception as exception:
            with job.lock:
                if job.status != CANCELLED:
                    job.status = FAILED
                    job.error = str(exception)
                    logger.error(
                        QUERY_JOB_FAILED_LOG,
                        job.job_id,
                        job.error,
                    )

        else:
            with job.lock:
                if job.status != CANCELLED:
                    job.result = result
                    job.status = COMPLETED
                    logger.info(QUERY_JOB_COMPLETED_LOG, job.job_id)

        finally:
            job.done_event.set()

    def wait_for_result(self, job_id: str):
        job = self.get_job(job_id)

        if job is None:
            return None

        job.done_event.wait()

        with job.lock:
            if job.status == COMPLETED:
                return job.result

            return None

    def stop_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)

        if job is None:
            return False

        with job.lock:
            if job.status in {
                COMPLETED,
                CANCELLED,
                FAILED,
            }:
                logger.info(
                    QUERY_CANCEL_REJECTED_LOG,
                    job_id,
                    job.status,
                )
                return False

            job.status = CANCELLED

        logger.info(
            QUERY_CANCEL_REQUESTED_LOG,
            job_id,
        )

        job.cancel_event.set()
        job.done_event.set()

        logger.info(
            QUERY_JOB_CANCELLED_LOG,
            job_id,
        )

        return True

    def remove_job(self, job_id: str) -> None:
        """Forget a job. A still-running worker keeps its own reference and finishes safely."""
        with self.jobs_lock:
            self.jobs.pop(job_id, None)

    def get_job(
        self,
        job_id: str,
    ) -> Optional[QueryJob]:
        with self.jobs_lock:
            return self.jobs.get(job_id)

    def get_status(
        self,
        job_id: str,
    ) -> Optional[Dict[str, Any]]:
        job = self.get_job(job_id)

        if job is None:
            return None

        with job.lock:
            return {
                "job_id": job.job_id,
                "status": job.status,
                "result": job.result,
                "error": job.error,
            }


query_job_manager = QueryJobManager()
