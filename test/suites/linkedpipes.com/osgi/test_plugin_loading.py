"""
Check that the executor can load all plugins.

The executor starts even when some classes can't be loaded, or a definition of
a plugin can't be read. It only writes a warning to the log. For this reason
it is not enough to check that the executor is running.
"""

import re
import xml.etree.ElementTree
import zipfile

import pytest
import rdflib

from runtime.compose import docker

PLUGIN_DIRECTORY = "/opt/lp-etl/components"

JAR_TEMPLATE = rdflib.URIRef("http://linkedpipes.com/ontology/JarTemplate")


@pytest.fixture(scope="module")
def loaded_count(standalone_executor):
    return standalone_executor.wait_for_plugins()


@pytest.fixture(scope="module")
def jars(standalone_executor, tmp_path_factory) -> dict[str, set[str]]:
    """Map names of plugin files in the image to IRIs of their components."""
    target = tmp_path_factory.mktemp("plugins") / "components"
    docker("cp", f"{standalone_executor.container_id}:{PLUGIN_DIRECTORY}", str(target))
    return {path.name: _component_iris(path) for path in target.rglob("*.jar")}


def _component_iris(path) -> set[str]:
    result = set()
    with zipfile.ZipFile(path) as jar:
        for name in jar.namelist():
            if not (name.startswith("LP-ETL/") and name.endswith("definition.jsonld")):
                continue
            try:
                graph = rdflib.Graph().parse(data=jar.read(name), format="json-ld")
            except ValueError:
                # Reported as a file without components.
                continue
            result |= {str(iri) for iri in graph.subjects(rdflib.RDF.type, JAR_TEMPLATE)}
    return result


def test_executor_loads_all_components(standalone_executor, loaded_count, jars):
    assert loaded_count is not None, \
        "Executor failed to load plugins:\n" + _errors(standalone_executor.log())
    expected = set().union(*jars.values())
    assert expected, "There are no plugins in the image."
    assert loaded_count == len(expected), _errors(standalone_executor.log())


def test_every_plugin_file_defines_component(jars):
    without_components = [name for name, components in jars.items() if not components]
    assert without_components == []


def test_all_classes_can_be_loaded(standalone_executor, loaded_count):
    log = standalone_executor.log()
    assert re.findall(r"Can't load (?:class|component|plugin|bundle).*", log) == []


def test_image_contains_all_plugins_from_repository(platform_images, jars):
    if not platform_images.build:
        pytest.skip("Existing image may contain a different set of plugins, use --build.")
    root = xml.etree.ElementTree.parse(platform_images.repository / "plugins" / "pom.xml")
    modules = {item.text for item in root.iter("{http://maven.apache.org/POM/4.0.0}module")}
    assert {re.sub(r"-[\d.]+\.jar$", "", name) for name in jars} == modules


def _errors(log: str) -> str:
    lines = [line for line in log.splitlines() if re.search(r"ERROR|WARN|Caused by", line)]
    return "\n".join(lines[:60])
