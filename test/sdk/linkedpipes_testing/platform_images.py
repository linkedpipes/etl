"""Start LP-ETL in containers."""

import collections.abc
import dataclasses
import pathlib
import re
import time

from runtime import ComposeProject, RuntimeEnvironmentError
from runtime.compose import image_exists

COMPOSE_FILE = pathlib.Path(__file__).parent / "platform" / "compose.yaml"

SERVICES = ("storage", "executor", "executor-monitor", "frontend")

DEFAULT_TEMPLATE = "linkedpipes/etl-{service}:latest"


@dataclasses.dataclass(frozen=True)
class PlatformImages:
    """Images to test, call prepare before the first start."""

    template: str = DEFAULT_TEMPLATE
    # Build the images from this repository.
    build: bool = False
    # Download the images, building has priority.
    pull: bool = False

    def __post_init__(self):
        if "{service}" not in self.template:
            raise ValueError("Image template must contain '{service}', "
                             f"for example {DEFAULT_TEMPLATE}")

    @property
    def repository(self) -> pathlib.Path:
        return COMPOSE_FILE.parents[4]

    def image(self, service: str) -> str:
        return self.template.replace("{service}", service)

    def project(self, name: str) -> ComposeProject:
        return ComposeProject(name, COMPOSE_FILE, {
            "LP_TEST_IMAGE_" + service.upper().replace("-", "_"): self.image(service)
            for service in SERVICES
        })

    def prepare(self, project: ComposeProject, services: collections.abc.Iterable[str]) -> None:
        """Make sure there are images for given services."""
        if self.build:
            # Always build all, so images with the same tag are not a mix of versions.
            project.build(show_output=True)
        elif self.pull:
            project.pull(*services)
        missing = [self.image(service) for service in services
                   if not image_exists(self.image(service))]
        if missing:
            raise RuntimeEnvironmentError(
                f"Missing LP-ETL images: {', '.join(missing)}\n"
                "Use --build to build them from the repository, --pull to download them, "
                "or --lp-image-template to test other images.")

    def start(self, project: ComposeProject, *services: str, **kwargs) -> None:
        project.up(*services, build=False, **kwargs)


class StandaloneExecutor:
    """Executor without the rest of LP-ETL, it may fail to start."""

    # The executor writes one of these when it is done with loading plugins.
    _LOADED = re.compile(r"Loaded '(\d+)' component bundles")
    _FAILED = re.compile(r"Failed to load '\d+' bundles|Can't start OSGI!")

    def __init__(self, project: ComposeProject):
        self._project = project

    @property
    def container_id(self) -> str:
        return self._project.containers()["executor"]["Id"]

    def log(self) -> str:
        return self._project.logs("executor")

    def wait_for_plugins(self, timeout: float = 180) -> int | None:
        """Return number of loaded components, or None when loading failed."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            running = self._project.containers()["executor"]["State"]["Running"]
            # Read the log after the state, so we do not miss last lines.
            log = self.log()
            if match := self._LOADED.search(log):
                return int(match.group(1))
            if self._FAILED.search(log) or not running:
                return None
            time.sleep(0.5)
        raise RuntimeEnvironmentError(
            f"Executor has not loaded plugins in {timeout} s:\n{self.log()[-4000:]}")
