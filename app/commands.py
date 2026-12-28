"""Work a button starts that can outlast a page request: approving a request, "Search now". Reading one download link
may take seconds, and a reverse proxy gives up on the answer long before the last one, while the work goes on.

`run` answers with the result when it comes quickly, else says the work goes on in the background. The same work asked
for again while it runs is that one, never a second. Nothing of it is kept across a restart: each caller leaves its
database in a state the work can be started from again."""
import asyncio

GRACE = 1.5  # seconds a request waits for a quick result
tasks: dict[tuple, asyncio.Task] = {}
_left: set[tuple] = set()  # work whose page was answered before the end


def running(*start) -> bool:
    """True while some work runs whose key begins like this."""
    return any(key[:len(start)] == start for key in tasks)


async def run(key, work, left):
    """(True, result of `work()`) or (False, None) when it goes on without the page; then `left(result, exc)` is called
    at the end. An exception raised in time reaches the caller."""
    task = tasks.get(key)
    if task is None:
        task = tasks[key] = asyncio.create_task(_carry_out(key, work, left))
    await asyncio.wait({task}, timeout=GRACE)
    if not task.done():  # read now: it may have ended since the wait gave up
        _left.add(key)
        return False, None
    result, exc = task.result()
    if exc:
        raise exc
    return True, result


async def _carry_out(key, work, left):
    import services
    services.patient.set(True)
    result = exc = None
    try:
        result = await work()
    except Exception as e:  # noqa: BLE001  handed to the page or to `left`
        exc = e
    finally:
        tasks.pop(key, None)
        gone = key in _left
        _left.discard(key)
    if gone:
        left(result, exc)
    return result, exc
