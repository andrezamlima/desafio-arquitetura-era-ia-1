import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..ports import JobProgress, JobRunner


class _Job(JobProgress):
    def __init__(self, deadline_s: float) -> None:
        self.state = "pending"
        self.done = 0
        self.total: int | None = None
        self.reason: str | None = None
        self.value: Any = None
        self._deadline = time.monotonic() + deadline_s
        self._deadline_s = deadline_s
        self._lock = threading.Lock()

    # --- JobProgress: visto pela tarefa ---
    def report(self, done: int, total: int) -> None:
        with self._lock:
            self.done, self.total = done, total

    def cancelled(self) -> bool:
        self._expire()
        return self.state == "failed"

    # --- transições ---
    def _expire(self) -> None:
        with self._lock:
            if self.state in ("pending", "running") and time.monotonic() > self._deadline:
                self.state = "failed"
                self.reason = f"prazo de {self._deadline_s:g} s excedido sem concluir a tarefa"

    def start(self) -> bool:
        with self._lock:
            if self.state != "pending":
                return False
            self.state = "running"
            return True

    def finish(self, value: Any) -> None:
        with self._lock:
            if self.state == "running":
                self.state, self.value = "done", value

    def fail(self, reason: str) -> None:
        with self._lock:
            if self.state in ("pending", "running"):
                self.state, self.reason = "failed", reason

    def snapshot(self) -> dict:
        self._expire()
        with self._lock:
            body: dict = {"state": self.state}
            if self.total is not None:
                body["progress"] = f"{self.done}/{self.total}"
            if self.state == "failed":
                body["reason"] = self.reason
            return body


class InMemoryJobRunner(JobRunner):
    """Executa tarefas em threads do próprio processo, com estado em memória (ADR 0004).

    Toda tarefa tem prazo: passado o prazo ela vira `failed` (com motivo) mesmo que a thread
    ainda esteja em andamento. A tarefa consulta `cancelled()` e para de chamar o gateway.
    """

    def __init__(self, deadline_s: float, max_parallel_jobs: int = 4) -> None:
        self._deadline_s = deadline_s
        self._jobs: dict[str, _Job] = {}
        self._pool = ThreadPoolExecutor(max_workers=max_parallel_jobs, thread_name_prefix="job")

    def submit(self, work: Callable[[JobProgress], Any]) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = _Job(self._deadline_s)
        self._jobs[job_id] = job
        self._pool.submit(self._run, job, work)
        return job_id

    @staticmethod
    def _run(job: _Job, work: Callable[[JobProgress], Any]) -> None:
        if not job.start():
            return
        try:
            job.finish(work(job))
        except Exception as error:  # a tarefa nunca fica presa em running
            job.fail(str(error) or error.__class__.__name__)

    def status(self, job_id: str) -> dict | None:
        job = self._jobs.get(job_id)
        return job.snapshot() if job else None

    def result(self, job_id: str) -> Any | None:
        job = self._jobs.get(job_id)
        if job is None or job.snapshot()["state"] != "done":
            return None
        return job.value
