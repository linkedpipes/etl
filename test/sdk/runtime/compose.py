"""Thin wrapper of the Docker command line."""

import json
import os
import pathlib
import subprocess


class RuntimeEnvironmentError(Exception):
    """Containers can't be managed as requested."""


def docker(*args: str, env: dict | None = None, check: bool = True,
           show_output: bool = False) -> subprocess.CompletedProcess:
    """Output is either returned, or written to the terminal."""
    try:
        result = subprocess.run(
            ["docker", *args], env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL,
            capture_output=not show_output, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as ex:
        raise RuntimeEnvironmentError("Command 'docker' is not available.") from ex
    if check and result.returncode != 0:
        raise RuntimeEnvironmentError(
            f"Command 'docker {' '.join(args)}' failed:\n{(result.stderr or '')[-4000:]}")
    return result


def image_exists(image: str) -> bool:
    """Return true when there is a local copy of the image."""
    result = docker("image", "inspect", image, "--format", "{{.Id}}", check=False)
    if result.returncode == 0:
        return True
    if "no such image" in result.stderr.lower():
        return False
    # For example Docker is not running.
    raise RuntimeEnvironmentError(f"Can't inspect image '{image}':\n{result.stderr}")


class ComposeProject:

    def __init__(self, name: str, file: pathlib.Path, env: dict | None = None):
        self.name = name
        self.file = file
        self._env = env

    def up(self, *services: str, build: bool = True, pull: bool = False,
           wait: bool = True, dependencies: bool = True, timeout: int = 180) -> None:
        """Start services and wait till they are healthy."""
        # Build separately, so building does not count to the timeout.
        if build:
            self.build(*services, pull=pull)
        try:
            self._compose(
                "up", "--detach", "--no-build",
                *(["--wait", "--wait-timeout", str(timeout)] if wait else []),
                *([] if dependencies else ["--no-deps"]),
                *services)
        except RuntimeEnvironmentError as ex:
            # The command does not say why a service is not healthy.
            raise RuntimeEnvironmentError(f"{ex}\nLogs:\n{self.logs()[-4000:]}") from ex

    def build(self, *services: str, pull: bool = False, show_output: bool = False) -> None:
        """Build images from Dockerfiles, pull updates their base images."""
        self._compose("build", *(["--pull"] if pull else []), *services,
                      show_output=show_output)

    def pull(self, *services: str) -> None:
        """Download given services, or all that are not built from a Dockerfile."""
        self._compose("pull", *(services or ["--ignore-buildable"]))

    def down(self) -> None:
        """Remove containers, networks and volumes."""
        self._compose("down", "--volumes", "--remove-orphans", "--timeout", "2")

    def logs(self, *services: str) -> str:
        result = self._compose("logs", "--no-color", "--no-log-prefix", *services)
        return result.stdout + result.stderr

    def containers(self) -> dict[str, dict]:
        """Return docker inspect output for each service, including stopped ones."""
        ids = self._compose("ps", "--all", "--quiet").stdout.split()
        if not ids:
            return {}
        return {
            item["Config"]["Labels"]["com.docker.compose.service"]: item
            for item in json.loads(docker("inspect", *ids).stdout)
        }

    def networks(self) -> list[str]:
        return docker("network", "ls", "--format", "{{.Name}}", "--filter",
                      f"label=com.docker.compose.project={self.name}").stdout.split()

    def _compose(self, *args: str, show_output: bool = False) -> subprocess.CompletedProcess:
        return docker("compose", "--project-name", self.name, "--file", str(self.file),
                      *args, env=self._env, show_output=show_output)


def remove_projects(prefix: str) -> None:
    """Remove what is left after interrupted runs."""
    projects = json.loads(docker("compose", "ls", "--all", "--format", "json").stdout)
    for name in (project["Name"] for project in projects):
        if name.startswith(prefix):
            docker("compose", "--project-name", name, "down",
                   "--volumes", "--remove-orphans", "--timeout", "2")
