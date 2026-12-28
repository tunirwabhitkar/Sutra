from anyio import abc as anyio_abc
from anyio.from_thread import BlockingPortal


anyio_abc.BlockingPortal = BlockingPortal
