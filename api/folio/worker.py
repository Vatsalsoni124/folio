"""Run the private document queue without placing connection secrets in arguments."""

import os

from redis import Redis
from rq import SpawnWorker, Worker
from rq.serializers import JSONSerializer

from .parser import queue_cipher


def main() -> None:
    queue_cipher()
    worker_class = SpawnWorker if os.name == "nt" else Worker
    with Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=5, socket_timeout=420) as connection:
        worker = worker_class(["folio-documents"], connection=connection, serializer=JSONSerializer,
                              log_job_description=False)
        worker.work()


if __name__ == "__main__":
    main()
