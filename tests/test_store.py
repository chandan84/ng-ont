"""Several servers, one store. Runs on a folder, and on a real S3 server when S3_TEST_URL is set."""
import os
import threading
import uuid

import pytest

from ngont import graph, release
from ngont.config import settings
from ngont.store import ANY, Conflict, FileStore, S3Store, shared


@pytest.fixture(params=["folder", "s3"])
def any_store(request, tmp_path):
    if request.param == "s3":
        if not os.environ.get("S3_TEST_URL"):
            pytest.skip("S3_TEST_URL not set")
        object.__setattr__(settings, "store", f"{os.environ['S3_TEST_URL']}/{uuid.uuid4().hex}")
    return shared()


def test_only_the_first_writer_wins(any_store):
    s = any_store
    assert s.get("a/b") is None
    s.put("a/b", b"1", None)
    with pytest.raises(Conflict):
        s.put("a/b", b"2", None)
    tag = s.get("a/b")[1]
    s.put("a/b", b"3", tag)
    with pytest.raises(Conflict):
        s.put("a/b", b"4", tag)
    s.put("a/c", b"5", ANY)
    assert s.get("a/b")[0] == b"3" and s.keys("a/") == ["a/b", "a/c"]
    with pytest.raises(Conflict):
        s.put("missing", b"x", tag)


def test_ten_servers_publish_at_once_and_nothing_is_lost(any_store, facts_v3):
    errors = []

    def server(i):
        try:
            doc = f"SOP-X-{i}"
            release.update(lambda st: release.publish(st, doc, "1", graph.facts_to_quads(facts_v3, doc, "1"), [], approved_by="t") and None)
        except Exception as e:
            errors.append(e)

    ts = [threading.Thread(target=server, args=(i,)) for i in range(10)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
    store, _ = release.load()
    assert len(release.current_graphs(store)) == 10


def test_an_older_version_cannot_replace_a_newer_one(any_store, facts_v3):
    def pub(v):
        q = graph.facts_to_quads(facts_v3, "D", v)
        p = graph.provenance_quads("D", v, source="x", sha256="x", model="m", prompt="p")
        return release.update(lambda st: release.publish(st, "D", v, q, p, approved_by="t") and None)

    pub("9")
    pub("10")
    with pytest.raises(release.OutOfDate):
        pub("9")
    with pytest.raises(release.OutOfDate):
        pub("8")
    pub("10")                                     # a retry of the live version is fine
    store, _ = release.load()
    assert [g.value[-3:] for g in release.current_graphs(store)] == ["v10"]


def test_agents_see_a_new_release_at_once_and_never_the_sample(any_store, facts_v3, monkeypatch):
    m = pytest.importorskip("agents.mcp_server")
    m._live.cache_clear()
    monkeypatch.setenv("NGONT_STORE", settings.store)
    with pytest.raises(RuntimeError, match="nothing is published"):
        m.steps_requiring_auth()
    release.update(lambda st: release.publish(st, "D", "1", graph.facts_to_quads(facts_v3, "D", "1"), []) and None)
    assert len(m.steps_requiring_auth()) == 1
    release.update(lambda st: release.publish(st, "E", "1", graph.facts_to_quads(facts_v3, "E", "1"), []) and None)
    assert len(m.steps_requiring_auth()) == 2


def test_a_key_cannot_leave_the_folder(tmp_path):
    with pytest.raises(ValueError):
        FileStore(tmp_path / "s").put("../evil", b"x")


def test_restore_refuses_to_overwrite(any_store, tmp_path, facts_v3):
    from ngont.store import main

    release.update(lambda st: release.publish(st, "D", "1", graph.facts_to_quads(facts_v3, "D", "1"), []) and None)
    main("release-to", str(tmp_path / "copy"))
    with pytest.raises(Conflict):
        main("release-from", str(tmp_path / "copy"))


def test_s3_errors_are_not_mistaken_for_empty(monkeypatch):
    pytest.importorskip("boto3")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "x")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    from botocore.exceptions import BotoCoreError

    from ngont import store

    store._s3.cache_clear()
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://127.0.0.1:9")
    try:
        with pytest.raises(BotoCoreError):
            S3Store("s3://b/p").get("k")
    finally:
        store._s3.cache_clear()
