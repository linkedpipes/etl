import urllib.parse

from linkedpipes._util import resources, value, wait_until
from linkedpipes.errors import LinkedPipesError

LP = "http://linkedpipes.com/ontology/"
ETL = "http://etl.linkedpipes.com/ontology/"
PREF_LABEL = "http://www.w3.org/2004/02/skos/core#prefLabel"

FINAL_STATUSES = {"finished", "failed", "cancelled"}


class Execution:

    def __init__(self, client, iri: str, pipeline: str):
        self.iri = iri
        self.pipeline = pipeline
        self._client = client

    @property
    def status(self) -> str:
        """Last part of the status IRI, for example: queued, running, finished."""
        overview = self._client.get(
            "/executions-overview", params={"iri": self.iri}, accept="*/*").json()
        return overview["status"]["@id"].rsplit("/", 1)[-1]

    def wait(self, timeout: float = 120) -> "Execution":
        wait_until(lambda: self.status in FINAL_STATUSES, timeout,
                   f"Execution {self.iri} has not ended")
        return self

    def log(self) -> str:
        response = self._client.get(
            "/executions-logs", params={"iri": self.iri}, accept="*/*")
        response.encoding = "utf-8"
        return response.text

    def assert_succeeded(self) -> "Execution":
        status = self.status
        assert status == "finished", \
            f"Execution {self.iri} is '{status}', end of the log:\n{self._log_tail()}"
        return self

    def assert_failed(self) -> "Execution":
        status = self.status
        assert status == "failed", f"Execution {self.iri} is '{status}', it should have failed."
        return self

    def output(self, component: str, binding: str) -> "DataUnit":
        """
        Return data of a component port, the component is identified by the
        label in the pipeline.
        """
        component_iri = self._component_iri(component)
        items = {
            item["@id"]: item for item in resources(
                self._client.get("/executions", params={"iri": self.iri}).json())
        }
        if component_iri not in items:
            raise LinkedPipesError(f"Component '{component}' was not executed.")
        units = {
            value(items[ref["@id"]], ETL + "binding"): value(items[ref["@id"]], ETL + "debug")
            for ref in items[component_iri].get(ETL + "dataUnit", [])
        }
        if binding not in units:
            raise LinkedPipesError(
                f"Component '{component}' has no port '{binding}', use one of: {sorted(units)}")
        execution_id = self.iri.rsplit("/", 1)[-1]
        return DataUnit(self._client, f"{execution_id}/{units[binding]}")

    def delete(self) -> None:
        self._client.request("DELETE", "/executions", params={"iri": self.iri})

    def _component_iri(self, label: str) -> str:
        labels = {
            item["@id"]: value(item, PREF_LABEL)
            for item in resources(self._client.get_pipeline(self.pipeline))
            if LP + "Component" in item.get("@type", [])
        }
        matching = [iri for iri, item in labels.items() if item == label]
        if len(matching) != 1:
            raise LinkedPipesError(
                f"There are {len(matching)} components with label '{label}', "
                f"the pipeline has: {sorted(map(str, labels.values()))}")
        return matching[0]

    def _log_tail(self, lines: int = 40) -> str:
        try:
            return "\n".join(self.log().splitlines()[-lines:])
        except LinkedPipesError as ex:
            return f"(log is not available: {ex})"


class DataUnit:
    """Files stored by a component, RDF is available as files as well."""

    def __init__(self, client, path: str):
        self._client = client
        self._path = path

    def files(self) -> list[str]:
        """Return sorted paths of all files, including those in directories."""
        return sorted(self._list(""))

    def read_bytes(self, file: str) -> bytes:
        path = f"/debug/data/{self._path}/{urllib.parse.quote(file)}"
        return self._client.get(path, accept="*/*").content

    def read_text(self, file: str) -> str:
        return self.read_bytes(file).decode("utf-8")

    def _list(self, directory: str):
        path = f"/debug/metadata/{self._path}/{urllib.parse.quote(directory)}".rstrip("/")
        content = self._client.get(path, accept="*/*").json()
        for entry in content.get("data", []):
            if entry["type"] == "dir":
                yield from self._list(directory + entry["name"] + "/")
            else:
                yield directory + entry["name"]
