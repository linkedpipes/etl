"""Information about an environment available without starting it."""

import dataclasses
import pathlib

import yaml


@dataclasses.dataclass(frozen=True)
class ServiceDefinition:
    name: str
    # Directory with Dockerfile, None for a service using an image.
    build: pathlib.Path | None
    image: str | None


@dataclasses.dataclass(frozen=True)
class EnvironmentDefinition:
    file: pathlib.Path
    services: tuple[ServiceDefinition, ...]

    @property
    def variant(self) -> str:
        """For 'compose.solr-v9.yaml' return 'solr-v9', for 'compose.yaml' an empty string."""
        return self.file.stem.removeprefix("compose").removeprefix(".")

    @staticmethod
    def load(file: pathlib.Path) -> "EnvironmentDefinition":
        content = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        services = []
        for name, service in (content.get("services") or {}).items():
            build = service.get("build")
            context = build.get("context", ".") if isinstance(build, dict) else build
            services.append(ServiceDefinition(
                name=name,
                build=(file.parent / context).resolve() if context else None,
                image=service.get("image")))
        return EnvironmentDefinition(file, tuple(services))


def find_environments(directory: pathlib.Path) -> list[EnvironmentDefinition]:
    """Each compose file in the directory is a separate environment."""
    files = {*directory.glob("compose.yaml"), *directory.glob("compose.*.yaml")}
    return [EnvironmentDefinition.load(file) for file in sorted(files)]
