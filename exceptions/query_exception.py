class QueryCancelledException(Exception):
    """
    Raised inside a query pipeline when its job has been stopped by the user.
    Handled by the query job manager; never returned to the client directly.
    """

    def __init__(self, job_id: str | None = None):
        super().__init__(f"Query job cancelled. job_id={job_id}")
        self.job_id = job_id
