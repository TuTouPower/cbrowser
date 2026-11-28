"""Single-process Browser Runner + UDS Agent entrypoint (t113 AC-006).

Replaces the supervisord-managed two-process layout. Both components are
asyncio-native, so one process runs them concurrently under tini and the
Node driver is gone (native CDP launch). Profile data, UDS surface, CDP and
terminal reporting are unchanged.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
from pathlib import Path
from typing import Any

from cbrowser.runtime_agent.agent import run_uds_agent
from cbrowser.runtime_agent.runner import BrowserRunner

logger = logging.getLogger("cbrowser.runtime_agent.merged_runtime")


def main() -> None:
    parser = argparse.ArgumentParser(description="Browser Runtime (merged)")
    parser.add_argument("--profile-id", required=True)
    parser.add_argument("--runtime-instance-id", required=True)
    parser.add_argument("--config-snapshot", required=True)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--user-data-dir", required=True)
    parser.add_argument("--events-dir")
    parser.add_argument("--engine-cache-dir", default="/data/engine-cache")
    parser.add_argument("--display", default=":99")
    parser.add_argument("--engine-build")
    parser.add_argument("--download-dir", default="/data/downloads")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] runtime: %(message)s"
    )
    runner = BrowserRunner(
        profile_id=args.profile_id,
        runtime_instance_id=args.runtime_instance_id,
        config_snapshot_path=args.config_snapshot,
        run_dir=args.run_dir,
        user_data_dir=args.user_data_dir,
        events_dir=args.events_dir,
        engine_cache_dir=args.engine_cache_dir,
        display=args.display,
        engine_build=args.engine_build,
    )

    asyncio.run(run_merged(runner, args))


async def run_merged(runner: Any, args: Any) -> None:
    """Async core: run runner and UDS agent in one process (testable)."""
    import signal

    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)
    stop_task = asyncio.create_task(stopping.wait())

    def spawn_agent() -> asyncio.Task:
        return asyncio.create_task(
            run_uds_agent(
                Path(args.run_dir),
                Path(args.download_dir),
                events_dir=args.events_dir,
            )
        )

    async def agent_supervisor() -> None:
        # t113 AC-006: an Agent failure must NOT tear down the browser.
        while not stopping.is_set():
            task = spawn_agent()
            done, _ = await asyncio.wait(
                [task, stop_task], return_when=asyncio.FIRST_COMPLETED
            )
            if stop_task in done:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                return
            exc = task.exception() if not task.cancelled() else None
            logger.warning(
                "UDS Agent exited; restarting in-process (error=%s)",
                type(exc).__name__ if exc else "none",
            )
            await asyncio.sleep(0.2)

    supervisor_task = asyncio.create_task(agent_supervisor())
    exit_task = getattr(runner, "exit_task", None)
    try:
        await runner.start()
        exit_task = getattr(runner, "exit_task", None)
        while not stopping.is_set():
            waits = [stop_task, supervisor_task]
            if exit_task is not None and not exit_task.done():
                waits.append(exit_task)
            done, _ = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            if stop_task in done or supervisor_task in done:
                break
            if exit_task is not None and exit_task in done:
                try:
                    await exit_task
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - keep UDS agent alive for /health and terminal events
                    logger.warning(
                        "Browser runner exited (%s); retaining UDS agent until shutdown",
                        type(exc).__name__,
                    )
                exit_task = None
    finally:
        stop_task.cancel()
        supervisor_task.cancel()
        await asyncio.gather(stop_task, supervisor_task, return_exceptions=True)
        await runner.stop()
        for signum in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(signum)


if __name__ == "__main__":
    main()
