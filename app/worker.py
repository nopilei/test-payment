from __future__ import annotations

import asyncio
import signal

from faststream import FastStream

from app.broker.broker import build_broker, ensure_topology
from app.broker.consumer import register_handlers
from app.db.session import dispose_engine
from app.logging import configure_logging, get_logger


async def _amain() -> None:
    configure_logging()
    log = get_logger("worker")

    broker = build_broker()
    register_handlers(broker)
    app = FastStream(broker)

    @app.on_startup
    async def _declare_topology() -> None:
        await ensure_topology(broker)
        log.info("worker.topology_declared")

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    log.info("worker.start")
    runner = asyncio.create_task(app.run(), name="faststream-app")
    stop_wait = asyncio.create_task(stop_event.wait(), name="stop-signal")
    done, pending = await asyncio.wait(
        {runner, stop_wait}, return_when=asyncio.FIRST_COMPLETED
    )
    log.info("worker.stopping")
    for t in pending:
        t.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    if runner in done:
        # Propagate exceptions from the runner, if any.
        runner.result()
    else:
        # Graceful broker shutdown.
        await broker.close()
    await dispose_engine()
    log.info("worker.stopped")


def main() -> None:
    asyncio.run(_amain())


if __name__ == "__main__":
    main()
