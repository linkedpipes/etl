"""
The client talks only to the frontend. The frontend performs steps, like adding
templates to a pipeline before an execution, that may differ between versions
of LP-ETL. Calling storage or executor-monitor directly would tie the client
to a single version.
"""

import dataclasses
import json
import mimetypes
import pathlib

import requests

from linkedpipes._util import resources, value
from linkedpipes.errors import LinkedPipesError
from linkedpipes.execution import Execution

LP = "http://linkedpipes.com/ontology/"
ETL = "http://etl.linkedpipes.com/ontology/"
PREF_LABEL = "http://www.w3.org/2004/02/skos/core#prefLabel"
JSON_LD = "application/ld+json"

RDF_CONTENT_TYPES = {
    ".trig": "application/trig",
    ".jsonld": JSON_LD,
    ".nq": "application/n-quads",
    ".zip": "application/zip",
}


@dataclasses.dataclass(frozen=True)
class ImportResult:
    """Map IRIs from the imported file to IRIs in the LP-ETL instance."""

    pipelines: dict[str, str]
    templates: dict[str, str]


class LinkedPipes:

    def __init__(self, url: str, request_timeout: float = 60):
        self.url = url.rstrip("/")
        self._request_timeout = request_timeout

    # Components and templates.

    def list_components(self) -> list[dict]:
        """Return all plugins and custom templates."""
        types = {LP + "JarTemplate", LP + "Template"}
        return [
            {
                "iri": item["@id"],
                "label": value(item, PREF_LABEL),
                "is_plugin": LP + "JarTemplate" in item["@type"],
            }
            for item in resources(self.get("/components-list").json())
            if types & set(item.get("@type", []))
        ]

    def import_templates(self, path, update_existing: bool = False) -> ImportResult:
        """
        Import custom templates from an RDF or ZIP file, pipelines in the file
        are ignored. LP-ETL assigns new IRIs to the templates, see the result.
        """
        return self._import(path, pipelines=False, update_existing=update_existing)

    def delete_template(self, iri: str) -> None:
        self.request("DELETE", "/components", params={"iri": iri})

    # Pipelines.

    def import_pipelines(self, path, update_existing_templates: bool = False) -> ImportResult:
        """Import pipelines, and templates they use, from an RDF or ZIP file."""
        return self._import(path, pipelines=True, update_existing=update_existing_templates)

    def list_pipelines(self) -> list[dict]:
        return [
            {"iri": item["@id"], "label": value(item, PREF_LABEL)}
            for item in resources(self.get("/pipelines-list").json())
            if LP + "Pipeline" in item.get("@type", [])
        ]

    def get_pipeline(self, iri: str) -> list:
        """Return pipeline definition as JSON-LD."""
        return self.get("/pipelines", params={"iri": iri}).json()

    def delete_pipeline(self, iri: str) -> None:
        self.request("DELETE", "/pipelines", params={"iri": iri})

    # Executions.

    def start(self, pipeline: str, inputs=()) -> Execution:
        """
        Start an execution of a stored pipeline and return without waiting.
        Inputs are paths to files for the pipeline input component.
        """
        files = [
            ("input", (path.name, path.read_bytes(), _content_type(path)))
            for path in map(pathlib.Path, inputs)
        ]
        response = self.request(
            "POST", "/executions", params={"pipeline": pipeline}, files=files or None)
        return Execution(self, response.json()["iri"], pipeline)

    def execute(self, pipeline: str, inputs=(), timeout: float = 120) -> Execution:
        """Execute a stored pipeline and wait till the execution ends."""
        return self.start(pipeline, inputs).wait(timeout)

    # HTTP.

    def get(self, path: str, **kwargs) -> requests.Response:
        return self.request("GET", path, **kwargs)

    def request(self, method: str, path: str, accept: str = JSON_LD, **kwargs) -> requests.Response:
        """Call the API, path is relative to /api/v1."""
        response = requests.request(
            method, self.url + "/api/v1" + path,
            headers={"Accept": accept}, timeout=self._request_timeout, **kwargs)
        if not response.ok:
            raise LinkedPipesError(
                f"{method} {response.url} failed with status "
                f"{response.status_code}:\n{response.text[:1000]}")
        return response

    def _import(self, path, pipelines: bool, update_existing: bool) -> ImportResult:
        path = pathlib.Path(path)
        options = {
            "@id": "http://localhost/options",
            "@type": LP + "UpdateOptions",
            ETL + "importPipeline": pipelines,
            ETL + "importNewTemplates": True,
            ETL + "updateExistingTemplates": update_existing,
        }
        response = self.request("POST", "/import", files={
            "pipeline": self._load_import(path),
            "options": ("options.jsonld", json.dumps(options), JSON_LD),
        })
        return _read_import_report(path, response.json(), pipelines)

    def _load_import(self, path: pathlib.Path) -> tuple[str, bytes, str]:
        """Return file name, content, and content type to send."""
        return path.name, path.read_bytes(), _content_type(path)


def _read_import_report(path: pathlib.Path, report: list, with_pipelines: bool) -> ImportResult:
    result = ImportResult({}, {})
    errors = []
    for item in resources(report):
        types = item.get("@type", [])
        if LP + "Pipeline" in types and with_pipelines:
            target = result.pipelines
        elif LP + "Template" in types:
            target = result.templates
        else:
            continue
        message = value(item, ETL + "errorMessage")
        local = item.get(ETL + "localResource")
        if message is not None or not local:
            errors.append(f"{item['@id']}: {message or 'not stored'}")
            continue
        target[item["@id"]] = local[0]["@id"]
    # The response is successful even when the import is not.
    if errors:
        raise LinkedPipesError(f"Can't import '{path}':\n" + "\n".join(errors))
    if not (result.pipelines if with_pipelines else result.templates):
        raise LinkedPipesError(
            f"There are no {'pipelines' if with_pipelines else 'templates'} in '{path}'.")
    return result


def _content_type(path: pathlib.Path) -> str:
    return (RDF_CONTENT_TYPES.get(path.suffix.lower())
            or mimetypes.guess_type(path.name)[0]
            or "application/octet-stream")
