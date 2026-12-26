import pathlib

import rdflib

from linkedpipes import Execution, ImportResult, LinkedPipes, LinkedPipesError
from linkedpipes_testing.tags import TEMPLATE, load_rdf


class TestLinkedPipes(LinkedPipes):
    """
    Client for a single test file. Paths are relative to the test file, and
    everything imported or executed can be removed by calling clean_up.
    """

    # This is not a class with tests.
    __test__ = False

    def __init__(self, url: str, directory: pathlib.Path):
        super().__init__(url)
        self._directory = directory
        self._executions: list[Execution] = []
        self._pipelines: list[str] = []
        self._templates: list[str] = []
        # From IRIs in imported files to IRIs in the LP-ETL instance.
        self._template_iris: dict[str, str] = {}

    def run(self, path, inputs=(), timeout: float = 120) -> Execution:
        """Import a file with one pipeline, execute it, and wait for the end."""
        pipelines = list(self.import_pipelines(path).pipelines.values())
        if len(pipelines) != 1:
            raise LinkedPipesError(f"There are {len(pipelines)} pipelines in '{path}'.")
        return self.execute(pipelines[0], inputs, timeout)

    def start(self, pipeline: str, inputs=()) -> Execution:
        execution = super().start(pipeline, [self._directory / item for item in inputs])
        self._executions.append(execution)
        return execution

    def _import(self, path, pipelines: bool, update_existing: bool) -> ImportResult:
        known = {item["iri"] for item in self.list_components()}
        result = super()._import(self._directory / path, pipelines, update_existing)
        self._template_iris.update(result.templates)
        self._pipelines.extend(result.pipelines.values())
        self._templates.extend(
            iri for iri in result.templates.values() if iri not in known)
        return result

    def _load_import(self, path: pathlib.Path) -> tuple[str, bytes, str]:
        """
        LP-ETL can connect a pipeline with a custom template only when both are
        in the same file. We allow templates to be imported from another file,
        so we need to replace references to them.
        """
        if not self._template_iris or path.suffix == ".zip":
            return super()._load_import(path)
        dataset = load_rdf(path)
        for subject, _, template, graph in list(dataset.quads((None, TEMPLATE, None, None))):
            local = self._template_iris.get(str(template))
            if local is not None:
                dataset.remove((subject, TEMPLATE, template, graph))
                dataset.add((subject, TEMPLATE, rdflib.URIRef(local), graph))
        content = dataset.serialize(format="nquads", encoding="utf-8")
        return path.with_suffix(".nq").name, content, "application/n-quads"

    def clean_up(self) -> None:
        for execution in self._executions:
            execution.delete()
        for iri in self._pipelines:
            self.delete_pipeline(iri)
        # The order of templates is not known, and a parent can be deleted
        # only after its children.
        remaining = list(dict.fromkeys(self._templates))
        while remaining:
            failed = []
            for iri in remaining:
                try:
                    self.delete_template(iri)
                except LinkedPipesError as ex:
                    failed.append((iri, ex))
            if len(failed) == len(remaining):
                raise failed[0][1]
            remaining = [iri for iri, _ in failed]
