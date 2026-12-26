import requests

from runtime.compose import ComposeProject, RuntimeEnvironmentError, docker


class Service:
    """Running container with shortcuts to use its HTTP interface."""

    def __init__(self, name: str, container: dict):
        self.name = name
        self.container_id: str = container["Id"]
        self.image: str = container["Config"]["Image"]
        self._ports = {
            int(port.split("/")[0]): int(bindings[0]["HostPort"])
            for port, bindings in container["NetworkSettings"]["Ports"].items()
            if bindings
        }

    def port(self, container_port: int | None = None) -> int:
        """Return port on this computer, the argument is optional for a single port."""
        if container_port is None and len(self._ports) == 1:
            return next(iter(self._ports.values()))
        if container_port in self._ports:
            return self._ports[container_port]
        raise RuntimeEnvironmentError(
            f"Service '{self.name}' does not publish port '{container_port or ''}', "
            f"published: {sorted(self._ports)}. Add it to 'ports' in the compose file.")

    def url(self, path: str = "/", port: int | None = None) -> str:
        return f"http://127.0.0.1:{self.port(port)}{path}"

    def request(self, method: str, path: str, **kwargs) -> requests.Response:
        """Response with an error status raises an exception."""
        kwargs.setdefault("timeout", 30)
        response = requests.request(method, self.url(path), **kwargs)
        response.raise_for_status()
        return response

    def get_json(self, path: str, **kwargs):
        return self.request("GET", path, **kwargs).json()

    def post_json(self, path: str, content, **kwargs) -> requests.Response:
        return self.request("POST", path, json=content, **kwargs)

    def execute(self, *command: str) -> str:
        """Run a command in the container and return the standard output."""
        return docker("exec", self.container_id, *command).stdout

    def logs(self) -> str:
        result = docker("logs", self.container_id)
        return result.stdout + result.stderr


class Environment:
    """Running services, available as attributes or items: env.solr, env["solr"]."""

    def __init__(self, project: ComposeProject):
        self.networks = project.networks()
        self.services = {
            name: Service(name, container) for name, container in project.containers().items()
        }

    def __getitem__(self, name: str) -> Service:
        if name not in self.services:
            raise RuntimeEnvironmentError(
                f"There is no service '{name}', use one of: {sorted(self.services)}")
        return self.services[name]

    def __getattr__(self, name: str) -> Service:
        # Called only when there is no such attribute.
        if name.startswith("_") or name == "services":
            raise AttributeError(name)
        return self[name]
