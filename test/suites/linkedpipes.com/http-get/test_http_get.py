import pathlib

SOURCE = pathlib.Path(__file__).parent / "files" / "people.csv"


def before_all(etl):
    etl.import_templates("templates.trig")


def test_file_is_downloaded(etl):
    execution = etl.run("download.trig").assert_succeeded()
    output = execution.output("Download", "FilesOutput")
    assert output.files() == ["people.csv"]
    assert output.read_bytes("people.csv") == SOURCE.read_bytes()


def test_execution_fails_for_missing_file(env, etl):
    execution = etl.run("missing.trig").assert_failed()
    assert execution.output("Download", "FilesOutput").files() == []
    # Make sure it failed because of the response from the server.
    assert '"GET /missing.csv HTTP/1.1" 404' in env.http.logs()


def test_custom_template_configures_component(etl):
    execution = etl.run("use-template.trig").assert_succeeded()
    output = execution.output("Download", "FilesOutput")
    assert output.files() == ["from-template.csv"]
    assert output.read_bytes("from-template.csv") == SOURCE.read_bytes()
