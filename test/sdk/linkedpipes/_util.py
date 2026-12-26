"""Internal helpers."""

import time


def wait_until(condition, timeout: float, message: str, interval: float = 0.25):
    """Return first truthy result of the condition."""
    deadline = time.monotonic() + timeout
    while True:
        result = condition()
        if result:
            return result
        if time.monotonic() > deadline:
            raise TimeoutError(f"{message} (waited {timeout} s)")
        time.sleep(interval)


def resources(document: list):
    """Iterate resources in all graphs of an expanded JSON-LD."""
    for item in document:
        if "@graph" in item:
            yield from item["@graph"]
        else:
            yield item


def value(resource: dict, predicate: str):
    values = resource.get(predicate)
    return values[0].get("@value") if values else None
