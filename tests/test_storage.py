"""The private file store (backend/storage.py) on a bucket (tests/fake_s3.py, no network) and on the disk."""
import hashlib
import logging
from datetime import timedelta

import httpx
import pytest

from backend import storage
from tests.fake_s3 import ENV, FakeS3


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(storage, "TRANSPORT", fake)
    monkeypatch.setattr(storage, "WAIT_S", 0)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    return fake


@pytest.fixture(params=["bucket", "disk"])
def store(request, tmp_path):
    if request.param == "bucket":
        request.getfixturevalue("s3")
    st = storage.open_store("photos", tmp_path / "files")
    assert st.kind == request.param
    return st


def test_signature_matches_amazons_own_examples():
    """https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html and sigv4-query-string-auth.html"""
    nothing, day = hashlib.sha256(b"").hexdigest(), "20130524T000000Z"
    base = {"host": "examplebucket.s3.amazonaws.com", "x-amz-content-sha256": nothing, "x-amz-date": day}
    who = ("wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY", "us-east-1", day)

    def sig(*a):
        return storage.signature(*who, *a)[1]
    assert sig("GET", "/test.txt", "", base | {"range": "bytes=0-9"}, nothing) == \
        "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    assert sig("GET", "/", "max-keys=2&prefix=J", base, nothing) == \
        "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"
    body = hashlib.sha256(b"Welcome to Amazon S3.").hexdigest()
    put = base | {"x-amz-content-sha256": body, "date": "Fri, 24 May 2013 00:00:00 GMT",
                  "x-amz-storage-class": "REDUCED_REDUNDANCY"}
    assert sig("PUT", "/test%24file.text", "", put, body) == \
        "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"
    query = storage._query({"X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Date": day, "X-Amz-Expires": "86400",
                            "X-Amz-SignedHeaders": "host",
                            "X-Amz-Credential": "AKIA" + "IOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request"})
    assert sig("GET", "/test.txt", query, {"host": base["host"]}, "UNSIGNED-PAYLOAD") == \
        "aeeed9bbccd4d02ee5c0109b86d86835f995330da4c265957d157751f604d404"


def test_put_get_list_delete(store, tmp_path):
    assert store.get("acme/J1/a.jpg") is None and store.list() == [] and store.list("acme/") == []
    store.put("acme/J1/a.jpg", b"one", "image/jpeg")
    store.put("acme/J1/a.jpg", b"one again")
    store.put("acme/J2/b.jpg", b"")
    big = tmp_path / "big.bin"
    big.write_bytes(bytes(range(256)) * 9000)                 # more than one block
    store.put("acme-2/J1/c.bin", big)
    assert store.get("acme/J1/a.jpg") == b"one again" and store.get("acme/J2/b.jpg") == b""
    assert store.fetch("acme-2/J1/c.bin", tmp_path / "back") and (tmp_path / "back").read_bytes() == big.read_bytes()
    assert not store.fetch("acme-2/J1/no.bin", tmp_path / "back2")
    assert {i.name: i.size for i in store.list("acme/")} == {"acme/J1/a.jpg": 9, "acme/J2/b.jpg": 0}
    assert len(store.list()) == 3
    store.delete("acme/J1/a.jpg")
    store.delete("acme/J1/a.jpg")                              # already gone: fine
    assert store.get("acme/J1/a.jpg") is None
    assert store.delete_all("acme/") == 1 and [i.name for i in store.list()] == ["acme-2/J1/c.bin"]
    storage.check(store)


@pytest.mark.parametrize("name", ["", "/a", "a/", "a//b", "../a", "a/../b", "a/..", ".env", "a/.b", "a\\b", "C:/x", "a b", "ā",
                                  "a\x00", "a\n", "a?x=1", "a%2e", "a.", "x" * 129, "a/" * 8 + "a", None, 5])
def test_bad_names(store, name):
    for call in (store.get, store.delete, store.link, lambda n: store.put(n, b"x"), lambda n: store.fetch(n, "x")):
        with pytest.raises(storage.BadName):
            call(name)


def test_bad_folders(store):
    for prefix in ("", "acme", "/", "../", "a/../", None):
        with pytest.raises(storage.BadName):
            store.delete_all(prefix)
    with pytest.raises(storage.BadName):
        store.list("acme")                                    # would also match acme-2


def test_areas_are_apart(s3, tmp_path):
    storage.open_store("photos", tmp_path).put("acme/x.jpg", b"1")
    backups = storage.open_store("backups", tmp_path)
    assert list(s3.files) == ["photos/acme/x.jpg"] and backups.list() == [] and backups.get("acme/x.jpg") is None


def test_long_lists(s3, tmp_path):
    s3.page = 3
    st = storage.open_store("photos", tmp_path)
    for n in range(8):
        st.put(f"acme/J{n}/a.jpg", b"x")
    s3.files["photos/acme/odd name & more.txt"] = b"put there by hand"
    assert len(st.list("acme/")) == 8
    assert st.delete_all("acme/") == 9 and s3.files == {}


def test_only_signed_requests_get_in(s3, tmp_path, monkeypatch):
    st = storage.open_store("photos", tmp_path)
    st.put("acme/J1/a.jpg", b"photo", "image/jpeg")
    link, web = st.link("acme/J1/a.jpg", 60), httpx.Client(transport=s3)
    r = web.get(link)
    assert r.content == b"photo" and r.headers["content-type"] == "image/jpeg"
    assert web.get(link.split("?")[0]).status_code == 403                     # no signature
    assert web.get(link.replace("a.jpg", "b.jpg")).status_code == 403         # another file
    assert web.get(link.replace("Expires=60", "Expires=600")).status_code == 403
    assert web.delete(link).status_code == 403
    s3.later = timedelta(seconds=61)
    assert web.get(link).status_code == 403                                   # too late
    assert "X-Amz-Expires=3600&" in st.link("acme/J1/a.jpg", 10**9)
    s3.later *= 0
    monkeypatch.setenv("S3_SECRET", "test-wrong-1")
    with pytest.raises(storage.StorageError, match="403 SignatureDoesNotMatch"):
        storage.open_store("photos", tmp_path).get("acme/J1/a.jpg")


def test_a_public_bucket_is_noticed(s3, tmp_path):
    s3.public = True
    with pytest.raises(storage.StorageError, match="PUBLIC"):
        storage.check(storage.open_store("check", tmp_path))
    assert s3.files == {}


def test_the_check_command(s3, monkeypatch, capsys):
    def run(code, text):
        assert storage.main(["check"]) == code
        out = capsys.readouterr().out
        assert text in out and s3.files == {} and not any(w in out for w in (ENV["S3_KEY_ID"], ENV["S3_SECRET"], "Signature="))
    run(0, "the bucket works")
    s3.public = True
    run(1, "NOT OK: the bucket is PUBLIC")
    s3.public, s3.fail = False, [403]
    run(1, "NOT OK: the file bucket: could not save (403 AccessDenied)")
    monkeypatch.delenv("S3_KEY_ID")
    run(1, "S3_KEY_ID missing")
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    run(1, "no S3_ variables are set")
    assert storage.main([]) == 2


def test_signed_links_are_not_logged(s3, tmp_path, caplog):
    caplog.set_level(logging.INFO)                            # the root logger, like a server with logging turned up
    storage.check(storage.open_store("check", tmp_path))
    assert "Signature" not in caplog.text and "http" not in caplog.text


def test_hiccups_are_tried_again_and_refusals_are_not(s3, tmp_path):
    st = storage.open_store("photos", tmp_path)
    s3.fail = [503, httpx.ConnectTimeout("x")]
    big = tmp_path / "f"
    big.write_bytes(b"0123456789" * 100)
    st.put("a/b", big)
    assert len(s3.requests) == 3 and st.get("a/b") == big.read_bytes()        # the whole file again, not the rest of it
    s3.requests.clear()
    s3.fail = [403, 200]
    with pytest.raises(storage.StorageError, match="403 AccessDenied"):
        st.get("a/b")
    assert len(s3.requests) == 1


def test_errors_and_logs_hold_no_keys_or_names(s3, tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    st = storage.open_store("photos", tmp_path)
    for fail in ([500] * 3, [httpx.ReadTimeout(ENV["S3_KEY_ID"])] * 3, [403]):
        s3.fail = list(fail)
        with pytest.raises(storage.StorageError) as e:
            st.put("acme/J1/a.jpg", b"x")
        text = f"{e.value!r} {e.value.__cause__!r} {st.conf!r} {caplog.text}"
        assert e.value.__suppress_context__ or e.value.__context__ is None
        assert not any(w in text for w in (ENV["S3_KEY_ID"], ENV["S3_SECRET"], "Signature=", "acme", "J1"))
        assert s3.files == {}


def test_half_a_bucket_is_an_error_not_the_disk(s3, tmp_path, monkeypatch):
    for k in ENV:
        with monkeypatch.context() as m:
            m.setenv(k, " ")
            with pytest.raises(storage.NotConfigured, match=k) as e:
                storage.open_store("photos", tmp_path)
            assert ENV["S3_SECRET"] not in str(e.value)
    for k, v in (("S3_ENDPOINT", "http://s3.example.com"), ("S3_ENDPOINT", "s3.example.com"),
                 ("S3_ENDPOINT", "https://s3.example.com/fm-test"), ("S3_BUCKET", "a/b"), ("S3_REGION", "EU west")):
        with monkeypatch.context() as m:
            m.setenv(k, v)
            with pytest.raises(storage.NotConfigured, match=k):
                storage.config()
    monkeypatch.setenv("S3_BUCKET", "not-there")
    with pytest.raises(storage.StorageError, match="NoSuchBucket"):
        storage.open_store("photos", tmp_path).get("a/b")


def test_disk_that_cannot_save(tmp_path):
    (tmp_path / "files").write_text("a file where the folder should be")
    with pytest.raises(storage.StorageError, match="could not save"):
        storage.Disk(tmp_path / "files").put("a/b", b"x")
