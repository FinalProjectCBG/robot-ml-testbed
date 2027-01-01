"""Trusted worker API against synthetic metadata, file streams and temporary worker disks."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event

import pytest

from test_pool_jobs import claim, site  # noqa: F401
from testbed.model_cache import CacheBusy, CacheError, ModelCache
from testbed.model_sources import resolve


A, B, C = "a" * 40, "b" * 40, "c" * 40
SHA256 = {A: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
          B: "cb8379ac2098aa165029e3938a51da0bcecfc008fd6795f401178647f96c5b34",
          C: "50ae61e841fac4e8f9e40baf2ad36ec868922ea48368c18f9535e47db56dd7fb"}
HF = "https://huggingface.co/lab/reach"
META = "https://huggingface.co/api/models/lab/reach/revision/"
POLICY = "arm/pick.npz"


class Provider:
    def __init__(self):
        self.metadata, self.responses, self.requests = {}, {}, []
        for revision, data in [(A, b"abc"), (B, b"def"), (C, b"ghi")]:
            self.metadata[META + revision + "?blobs=true"] = {
                "id": "lab/reach", "sha": revision, "gated": False, "private": False,
                "siblings": [{"rfilename": POLICY, "size": 3, "lfs": {"size": 3, "sha256": SHA256[revision]}}]}
            self.responses[f"{HF}/resolve/{revision}/{POLICY}"] = [data]

    def fetch(self, url):
        self.requests.append(url)
        return self.responses[url]

    def manifest(self, revision):
        return resolve(f"{HF}/blob/{revision}/{POLICY}", metadata=self.metadata.__getitem__)[0]

    def cache(self, directory, **kwargs):
        return ModelCache(directory, metadata=self.metadata.__getitem__, fetch=self.fetch, **kwargs)


@pytest.fixture
def source():
    return Provider()


def test_pinned_revision_only_and_reuse_across_jobs(tmp_path, source):
    approved = source.manifest(A)
    source.metadata[META + "main?blobs=true"] = source.metadata[META + B + "?blobs=true"]
    cache = source.cache(tmp_path)
    with cache.prepare(approved) as model:
        assert model.reuse == "fetched"
        path, digest = model.files["model/policy.npz"]
        assert path.read_bytes() == b"abc" and digest == "sha256:" + SHA256[A]
    with cache.prepare(approved, role="reference") as ref:
        assert ref.reuse == "reused"
        assert ref.files == {"reference/policy.npz": (path, digest)}
    assert cache.revisions() == [A]
    assert source.requests == [f"{HF}/resolve/{A}/{POLICY}"]


def test_restricted_or_changed_source_invalidates_preparation_and_reuse(tmp_path, source):
    approved = source.manifest(A)
    cache = source.cache(tmp_path)
    key = META + A + "?blobs=true"
    public = source.metadata[key]
    with cache.prepare(approved) as job:
        job.verify()
        for change in ({"gated": True}, {"private": True}, {"sha": B}, {"siblings": []}):
            source.metadata[key] = dict(public, **change)
            with pytest.raises(CacheError):
                job.verify()
            with pytest.raises(CacheError), cache.prepare(approved):
                pytest.fail("Restricted entry was reused")
    source.metadata[key] = public
    for bad in ({"private_upload": b"abc"}, dict(approved, size=1), dict(approved, checkpoint="../outside"),
                dict(approved, repository="lab/user@localhost"), dict(approved, files=[{"path": "../out"}])):
        with pytest.raises(CacheError), cache.prepare(bad):
            pytest.fail("Unchecked input reached the public model cache")
    assert len(source.requests) == 1


def test_invalid_download_never_publishes_or_exceeds_approved_size(tmp_path, source):
    def oversize():
        yield b"abc"
        yield b"x"
        pytest.fail("Unbounded stream was consumed beyond the approved size")

    approved = source.manifest(A)
    url = f"{HF}/resolve/{A}/{POLICY}"
    cache = source.cache(tmp_path)
    for invalid in ([b"ab"], [b"def"], oversize()):
        source.responses[url] = invalid
        with pytest.raises(CacheError), cache.prepare(approved):
            pytest.fail("A damaged model reached an executor")
        assert cache.revisions() == []
        assert sum(path.stat().st_size for path in tmp_path.rglob("*") if path.is_file()) == 0
    source.responses[url] = [b"a", b"bc"]
    with cache.prepare(approved) as complete:
        assert complete.reuse == "fetched"


def test_damaged_cache_fails_closed_even_with_an_identical_length_or_a_link(tmp_path, source):
    outside = tmp_path / "untouched"
    outside.write_bytes(b"abc")
    directory = tmp_path / "cache"
    cache = source.cache(directory)
    approved = source.manifest(A)
    with cache.prepare(approved) as job:
        path, _ = job.files["model/policy.npz"]
        for data in (b"x", b"def"):
            path.write_bytes(data)
            with pytest.raises(CacheError):
                job.verify()
            with pytest.raises(CacheError), cache.prepare(approved):
                pytest.fail("A damaged pinned model was reused")
            assert path.read_bytes() == data
        path.unlink()
        path.symlink_to(outside)
        with pytest.raises(CacheError):
            job.verify()
    with pytest.raises(CacheError), cache.prepare(approved):
        pytest.fail("A link reached the executor")
    assert outside.read_bytes() == b"abc"
    assert cache.revisions() == []


def test_new_revision_fetches_only_new_weights_and_keeps_unchanged_config(tmp_path, source):
    config = b'{"type":"smolvla"}'
    manifests = []
    for revision in [A, B]:
        files = source.metadata[META + revision + "?blobs=true"]["siblings"]
        files[0]["rfilename"] = "arm/model.safetensors"
        files.append({"rfilename": "arm/config.json", "size": 18, "blobId": "fd0c55ad4ba66fb569a1c7cf5baddbb9dd58eaaf"})
        source.metadata[f"{HF}/raw/{revision}/arm/config.json"] = {"type": "smolvla"}
        source.responses[f"{HF}/resolve/{revision}/arm/config.json"] = [config]
        source.responses[f"{HF}/resolve/{revision}/arm/model.safetensors"] = [b"abc" if revision == A else b"def"]
        manifests.append(resolve(f"{HF}/tree/{revision}/arm", metadata=source.metadata.__getitem__)[0])
    cache = source.cache(tmp_path)
    with cache.prepare(manifests[0]) as first, cache.prepare(manifests[1]) as second:
        assert sorted(first.files) == ["model/config.json", "model/model.safetensors"]
        assert second.files["model/config.json"] == first.files["model/config.json"]
        assert first.files["model/model.safetensors"][0].read_bytes() == b"abc"
        assert second.files["model/model.safetensors"][0].read_bytes() == b"def"
        first.verify()
    assert len(source.requests) == 3
    assert f"{HF}/resolve/{B}/arm/config.json" not in source.requests
    assert set(cache.revisions()) == {A, B}


def test_github_uses_ordinary_blob_hash_and_approved_raw_path(tmp_path, source):
    api = "https://api.github.com/repos/lab/reach"
    raw = f"https://raw.githubusercontent.com/lab/reach/{A}/{POLICY}"
    source.metadata.update({
        api: {"full_name": "lab/reach", "private": False, "visibility": "public"},
        api + "/commits/" + A: A,
        api + "/git/commits/" + A: {"sha": A, "tree": {"sha": B}},
        api + "/git/trees/" + B + "?recursive=1": {"sha": B, "truncated": False, "tree": [
            {"path": POLICY, "mode": "100644", "type": "blob", "size": 3,
             "sha": "f2ba8f84ab5c1bce84a7b441cb1959cfc7093b7f", "url": "http://localhost/"}]}})
    source.responses[raw] = [b"abc"]
    approved = resolve(f"https://github.com/lab/reach/blob/{A}/{POLICY}", metadata=source.metadata.__getitem__)[0]
    with source.cache(tmp_path).prepare(approved) as job:
        assert job.files["model/policy.npz"][0].read_bytes() == b"abc"
    assert source.requests == [raw]


def test_budget_and_pins_distinguish_impossible_and_temporarily_unavailable(tmp_path, source):
    cache = source.cache(tmp_path, budget=2)
    with pytest.raises(CacheError) as error, cache.prepare(source.manifest(A)):
        pytest.fail("Model does not fit")
    assert not isinstance(error.value, CacheBusy) and not source.requests
    cache.configure(budget=3, downloads=1)
    with cache.prepare(source.manifest(A)) as first, cache.prepare(source.manifest(A)) as second:
        first.verify()
        assert second.reuse == "reused"
        with pytest.raises(CacheBusy), cache.prepare(source.manifest(B)):
            pytest.fail("Pinned files were displaced")
        assert len(source.requests) == 1
    with cache.prepare(source.manifest(B)) as replacement:
        assert replacement.reuse == "fetched"
        assert cache.revisions() == [B] and not first.files["model/policy.npz"][0].exists()


def use(cache, manifest, **options):
    with cache.prepare(manifest, **options) as job:
        return job.reuse


def test_least_recent_idle_file_leaves_first_even_on_restart_and_lower_budget(tmp_path, source):
    cache = source.cache(tmp_path, budget=6)
    a, b, c = map(source.manifest, [A, B, C])
    assert use(cache, a) == use(cache, b) == "fetched"
    assert use(cache, a) == "reused"
    assert use(cache, c) == "fetched" and set(cache.revisions()) == {A, C}
    assert use(cache, a) == "reused"
    del cache
    restarted = source.cache(tmp_path, budget=6)
    assert use(restarted, b) == "fetched"
    assert use(restarted, a) == "reused"
    assert use(restarted, c) == "fetched"
    with restarted.prepare(c) as pinned:
        restarted.configure(budget=3, downloads=1)
        pinned.verify()
        assert restarted.revisions() == [C]


def test_disk_space_preflight_and_write_shortage_are_temporary(tmp_path, source, monkeypatch):
    import errno
    import shutil
    from types import SimpleNamespace


    cache = source.cache(tmp_path)
    approved = source.manifest(A)
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "disk_usage", lambda root: SimpleNamespace(free=2))
        with pytest.raises(CacheBusy):
            use(cache, approved)
    assert source.requests == []

    def out_of_space():
        yield b"a"
        raise OSError(errno.ENOSPC, "private disk details")

    source.responses[f"{HF}/resolve/{A}/{POLICY}"] = out_of_space()
    with pytest.raises(CacheBusy) as error:
        use(cache, approved)
    assert "private" not in str(error.value)
    assert cache.revisions() == []


class Blocked:
    def __init__(self, data):
        self.started = Event()
        self.resume = Event()
        self.data = data

    def __iter__(self):
        yield self.data[:1]
        self.started.set()
        if not self.resume.wait(8):
            raise TimeoutError
        yield self.data[1:]


def test_every_active_download_reserves_the_whole_file_and_honors_worker_limits(tmp_path, source):
    cache = source.cache(tmp_path, budget=7)
    first = source.responses[f"{HF}/resolve/{A}/{POLICY}"] = Blocked(b"abc")
    second = source.responses[f"{HF}/resolve/{B}/{POLICY}"] = Blocked(b"def")
    with ThreadPoolExecutor(2) as pool:
        try:
            one = pool.submit(use, cache, source.manifest(A))
            assert first.started.wait(2)
            two = pool.submit(use, cache, source.manifest(B))
            assert not second.started.wait(0.2)
            cache.configure(budget=7, downloads=2)
            assert second.started.wait(2)
            with pytest.raises(CacheBusy):
                use(cache, source.manifest(C))
            assert len(source.requests) == 2 and cache.revisions() == []
        finally:
            first.resume.set()
            second.resume.set()
        assert one.result(2) == two.result(2) == "fetched"
    assert set(cache.revisions()) == {A, B}


def test_one_waiter_can_cancel_without_stopping_the_other_or_fetching_twice(tmp_path, source):
    cache = source.cache(tmp_path, budget=3)
    blocked = source.responses[f"{HF}/resolve/{A}/{POLICY}"] = Blocked(b"abc")
    approved = source.manifest(A)
    cancel = Event()
    with ThreadPoolExecutor(2) as pool:
        try:
            one = pool.submit(use, cache, approved, cancel=cancel)
            assert blocked.started.wait(2)
            two = pool.submit(use, cache, approved)
            assert not two.done()
            with pytest.raises(TimeoutError):
                two.result(0.15)
            cancel.set()
            with pytest.raises(CacheError):
                one.result(2)
            assert not two.done()
        finally:
            blocked.resume.set()
        assert two.result(2) in ("reused", "fetched")
    assert len(source.requests) == 1 and cache.revisions() == [A]


def test_last_waiter_cancels_partial_transfer_and_queued_request_never_downloads(tmp_path, source):
    cache = source.cache(tmp_path, budget=6)
    blocked = Blocked(b"abc")
    finished = Event()
    extra = Event()

    def chunks():
        try:
            yield from blocked
            extra.set()
        finally:
            finished.set()

    source.responses[f"{HF}/resolve/{A}/{POLICY}"] = chunks()
    cancel = Event()
    with ThreadPoolExecutor(2) as pool:
        try:
            one = pool.submit(use, cache, source.manifest(A), cancel=cancel)
            assert blocked.started.wait(2)
            two = pool.submit(use, cache, source.manifest(B), cancel=cancel)
            cancel.set()
            for future in [one, two]:
                with pytest.raises(CacheError):
                    future.result(2)
        finally:
            blocked.resume.set()
        assert finished.wait(2) and not extra.is_set()
        assert use(cache, source.manifest(B)) == "fetched"
    assert cache.revisions() == [B] and len(source.requests) == 2
    assert sum(p.stat().st_size for p in tmp_path.iterdir()) == 3


def test_new_request_for_cancelled_file_waits_for_partial_cleanup_then_fetches(tmp_path, source):
    cache = source.cache(tmp_path, budget=3)
    approved = source.manifest(A)
    url = f"{HF}/resolve/{A}/{POLICY}"
    blocked = source.responses[url] = Blocked(b"abc")
    cancel = Event()
    with ThreadPoolExecutor(1) as pool:
        try:
            first = pool.submit(use, cache, approved, cancel=cancel)
            assert blocked.started.wait(2)
            cancel.set()
            with pytest.raises(CacheError, match="cancelled"):
                first.result(2)
            source.responses[url] = [b"abc"]
            second = pool.submit(use, cache, approved)
            with pytest.raises(TimeoutError):
                second.result(0.15)
            assert source.requests == [url]
        finally:
            blocked.resume.set()
        assert second.result(2) == "fetched"
    assert source.requests == [url, url] and cache.revisions() == [A]


def test_five_minutes_without_new_bytes_stops_even_a_blocked_reader(tmp_path, source):
    now = [0]
    cache = source.cache(tmp_path, clock=lambda: now[0])
    approved = source.manifest(A)

    def slow_but_progressing():
        for i, byte in enumerate((b"a", b"b", b"c"), start=1):
            now[0] = i * 299
            yield byte

    source.responses[f"{HF}/resolve/{A}/{POLICY}"] = slow_but_progressing()
    assert use(cache, approved) == "fetched"
    blocked = source.responses[f"{HF}/resolve/{B}/{POLICY}"] = Blocked(b"def")
    with ThreadPoolExecutor(1) as pool:
        try:
            stuck = pool.submit(use, cache, source.manifest(B))
            assert blocked.started.wait(2)
            now[0] += 299
            with pytest.raises(TimeoutError):
                stuck.result(0.15)
            now[0] += 1
            with pytest.raises(CacheError, match="stalled"):
                stuck.result(2)
        finally:
            blocked.resume.set()
        assert use(cache, source.manifest(C)) == "fetched"
    assert set(cache.revisions()) == {A, C}


@pytest.fixture
def https(source, monkeypatch):
    import http.client
    import io
    import json
    from types import SimpleNamespace

    class Connection:
        def __init__(self, host, timeout):
            self.host = host
            assert 0 < timeout <= 300
            self.sock = self

        def request(self, method, path, headers):
            self.url = f"https://{self.host}{path}"
            api.requests.append((method, self.url, headers))

        def getresponse(self):
            if self.url in source.metadata:
                payload = json.dumps(source.metadata[self.url]).encode()
                status, headers = 200, {}
            else:
                status, headers, payload = api.responses[self.url]
            response = io.BytesIO(payload)
            response.status, response.headers = status, headers
            response.getheader = headers.get
            return response

        def close(self):
            pass

    api = SimpleNamespace(requests=[], responses={})
    monkeypatch.setattr(http.client, "HTTPSConnection", Connection)
    return api


def test_hosted_transport_follows_only_trusted_hf_redirects_and_sends_no_credentials(tmp_path, source, https):
    url = f"{HF}/resolve/{A}/{POLICY}"
    storage = "https://cas-bridge.xethub.hf.co/xet-bridge-us/0000/ffff?test=offline"
    https.responses[url] = (302, {"Location": storage}, b"")
    https.responses[storage] = (200, {"Content-Length": "3"}, b"abc")
    cache = ModelCache(tmp_path)
    assert use(cache, source.manifest(A)) == "fetched"
    assert [target for _, target, _ in https.requests if target not in source.metadata] == [url, storage]
    for method, _, headers in https.requests:
        assert method == "GET" and not {"cookie", "authorization", "proxy-authorization"} & {
            key.lower() for key in headers}


def test_hf_us_cdn_accepts_only_the_direct_pinned_file_transfer(tmp_path, source, https):
    url = f"{HF}/resolve/{A}/{POLICY}"
    storage = "https://us.aws.cdn.hf.co/xet-bridge-us/" + "a" * 24 + "/" + "b" * 64 + "?test=offline"
    https.responses[url] = (302, {"Location": storage}, b"")
    https.responses[storage] = (200, {"Content-Length": "3"}, b"abc")
    cache = ModelCache(tmp_path)
    assert use(cache, source.manifest(A)) == "fetched"
    assert [target for _, target, _ in https.requests if target not in source.metadata] == [url, storage]
    assert use(cache, source.manifest(A)) == "reused"
    assert sum(target == storage for _, target, _ in https.requests) == 1


def test_hf_us_cdn_rejects_lookalikes_second_hops_and_wrong_bytes(tmp_path, source, https):
    cache = ModelCache(tmp_path)
    approved = source.manifest(A)
    url = f"{HF}/resolve/{A}/{POLICY}"
    host = "us.aws.cdn.hf.co"
    path = "/xet-bridge-us/" + "a" * 24 + "/" + "b" * 64
    cdn = f"https://{host}{path}?test=offline"
    for location in (cdn.replace("https:", "http:"), cdn.replace(host, "sub." + host),
                     cdn.replace(host, host + ".example.org"), cdn.replace(host, host + ":443"),
                     cdn.replace(host, host + "@localhost"), cdn.replace("-us/", "-eu/"),
                     cdn.replace("/aaa", "/aa"), cdn.replace("/bbb", "/bbbb"),
                     cdn.replace("/aaa", "/gaa"), cdn.replace("?", "/extra?"), cdn + "#fragment"):
        https.responses[url] = (302, {"Location": location}, b"")
        with pytest.raises(CacheError):
            use(cache, approved)
        assert https.requests[-1][1] == url
    same = f"/api/resolve-cache/models/lab/reach/{A}/{POLICY}"
    https.responses[url] = (307, {"Location": same}, b"")
    https.responses["https://huggingface.co" + same] = (302, {"Location": cdn}, b"")
    with pytest.raises(CacheError):
        use(cache, approved)
    assert https.requests[-1][1] == "https://huggingface.co" + same
    https.responses[url] = (302, {"Location": cdn}, b"")
    for reply in ((302, {"Location": url}, b""), (200, {}, b"abd"), (200, {}, b"abcd")):
        https.requests.clear()
        https.responses[cdn] = reply
        with pytest.raises(CacheError):
            use(cache, approved)
        assert [target for _, target, _ in https.requests if target not in source.metadata] == [url, cdn]
    assert cache.revisions() == []


def test_unsafe_redirects_partial_or_inconsistent_responses_never_reach_disk(tmp_path, source, https):
    cache = ModelCache(tmp_path)
    approved = source.manifest(A)
    url = f"{HF}/resolve/{A}/{POLICY}"
    storage = "cas-bridge.xethub.hf.co"
    for location in ("http://127.0.0.1/secret", "https://169.254.169.254/", "//localhost/",
                     f"https://{storage}@localhost/x", f"https://{storage}:1234/x",
                     f"https://{storage}.example.org/x", f"https://{storage}/../private",
                     "https://huggingface.co/api/private", f"https://{storage}/x#private"):
        https.responses[url] = (302, {"Location": location}, b"")
        with pytest.raises(CacheError) as error:
            use(cache, approved)
        assert "secret" not in str(error.value)
        assert all(target in source.metadata or target == url for _, target, _ in https.requests)
    for status, headers in [(403, {}), (206, {}), (200, {"Content-Length": "4"}),
                            (200, {"Content-Encoding": "gzip"}), (200, {"Content-Range": "bytes 0-2/4"})]:
        https.responses[url] = (status, headers, b"abc")
        with pytest.raises(CacheError):
            use(cache, approved)
    assert cache.revisions() == []


def test_hf_cache_redirect_must_preserve_approved_revision_and_file(tmp_path, source, https):
    cache = ModelCache(tmp_path)
    url = f"{HF}/resolve/{A}/{POLICY}"
    wrong = f"/api/resolve-cache/models/lab/reach/{B}/{POLICY}"
    https.responses[url] = (307, {"Location": wrong}, b"")
    with pytest.raises(CacheError):
        use(cache, source.manifest(A))
    assert https.requests[-1][1] == url
    same = f"/api/resolve-cache/models/lab/reach/{A}/{POLICY}?download=true"
    https.responses[url] = (307, {"Location": same}, b"")
    https.responses["https://huggingface.co" + same] = (200, {}, b"abc")
    assert use(cache, source.manifest(A)) == "fetched"


def test_offline_settings_cannot_fall_back_to_a_live_provider(tmp_path, source, https):
    for options in ({"metadata": source.metadata.__getitem__}, {"fetch": source.fetch}):
        with pytest.raises(CacheError):
            cache = ModelCache(tmp_path, **options)
            use(cache, source.manifest(A))
    assert not https.requests and not source.requests


def test_unsafe_cache_paths_and_bad_sandbox_roles_are_refused(tmp_path, source):
    real = tmp_path / "directory"
    real.mkdir()
    link = tmp_path / "linked"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(CacheError):
        use(source.cache(link / "nested"), source.manifest(A))
    assert not any(real.iterdir())
    cache = source.cache(real)
    with pytest.raises(CacheError):
        use(cache, source.manifest(A), role="../session")
    real.rename(tmp_path / "old")
    real.symlink_to(tmp_path / "old", target_is_directory=True)
    with pytest.raises(CacheError):
        use(cache, source.manifest(A))
    assert not source.requests


def test_last_cancellation_interrupts_blocked_https_even_without_incoming_bytes(tmp_path, source, https, monkeypatch):
    import http.client

    waiting, interrupted, cancel = Event(), Event(), Event()

    class HangingConnection(http.client.HTTPSConnection):
        def getresponse(self):
            if self.url not in source.metadata:
                waiting.set()
                interrupted.wait(5)
                raise ConnectionError
            return super().getresponse()

        def shutdown(self, how):
            interrupted.set()

    monkeypatch.setattr(http.client, "HTTPSConnection", HangingConnection)
    cache = ModelCache(tmp_path)
    with ThreadPoolExecutor(1) as pool:
        try:
            one = pool.submit(use, cache, source.manifest(A), cancel=cancel)
            assert waiting.wait(2)
            cancel.set()
            with pytest.raises(CacheError):
                one.result(2)
            assert interrupted.wait(1)
        finally:
            interrupted.set()
    assert cache.revisions() == []


def test_incomplete_on_restart_is_discarded_without_disturbing_an_active_owner(tmp_path, source):
    import shutil

    live, recovered = tmp_path / "live", tmp_path / "after-crash"
    first = source.cache(live, budget=3)
    blocked = source.responses[f"{HF}/resolve/{A}/{POLICY}"] = Blocked(b"abc")
    approved = source.manifest(A)
    with ThreadPoolExecutor(1) as pool:
        try:
            job = pool.submit(use, first, approved)
            assert blocked.started.wait(2)
            shutil.copytree(live, recovered)
            with pytest.raises(CacheError):
                source.cache(live)
        finally:
            blocked.resume.set()
        assert job.result(2) == "fetched"
    second = source.cache(recovered, budget=3)
    assert second.revisions() == [] and use(second, approved) == "fetched"
    assert len(source.requests) == 2


def test_revocation_during_download_blocks_handoff_to_executor(tmp_path, source):
    def revoked():
        yield b"abc"
        source.metadata[META + A + "?blobs=true"]["gated"] = True

    approved = source.manifest(A)
    source.responses[f"{HF}/resolve/{A}/{POLICY}"] = revoked()
    cache = source.cache(tmp_path)
    with pytest.raises(CacheError):
        use(cache, approved)
    assert cache.revisions() == []


def test_invalid_worker_limits_cannot_disable_the_budget_or_block_the_queue(tmp_path, source):
    cache = source.cache(tmp_path, budget=3)
    for size, downloads in [(0, 1), (3, 0), (True, 1), (3, 1.5), (float("nan"), 1)]:
        with pytest.raises(CacheError):
            cache.configure(budget=size, downloads=downloads)
    assert use(cache, source.manifest(A)) == "fetched"


def test_replaced_directory_cannot_redirect_a_transfer_or_a_pinned_job(tmp_path, source):
    root = tmp_path / "cache"
    cache = source.cache(root)
    old = tmp_path / "moved"
    blocked = source.responses[f"{HF}/resolve/{B}/{POLICY}"] = Blocked(b"def")
    with cache.prepare(source.manifest(A)) as held, ThreadPoolExecutor(1) as pool:
        try:
            job = pool.submit(use, cache, source.manifest(B))
            assert blocked.started.wait(2)
            root.rename(old)
            root.mkdir()
            for entry in old.iterdir():
                (root / entry.name).write_bytes(b"abc")
            with pytest.raises(CacheError):
                held.verify()
            blocked.resume.set()
            with pytest.raises(CacheError):
                job.result(2)
            assert sorted(entry.read_bytes() for entry in root.iterdir()) == [b"abc", b"abc"]
        finally:
            blocked.resume.set()
            root.rename(tmp_path / "new")
            old.rename(root)


def test_conflicting_size_for_same_digest_cannot_reduce_an_existing_reservation(tmp_path, source):
    cache = source.cache(tmp_path, budget=4)
    source.metadata[META + B + "?blobs=true"]["siblings"] = [
        {"rfilename": POLICY, "size": 1, "lfs": {"sha256": SHA256[A], "size": 1}}]
    with cache.prepare(source.manifest(A)) as pinned:
        with pytest.raises(CacheError):
            use(cache, source.manifest(B))
        with pytest.raises(CacheBusy):
            use(cache, source.manifest(C))
        pinned.verify()
    assert len(source.requests) == 1


def test_cancelled_prepared_job_cannot_pass_start_verification(tmp_path, source):
    cancel = Event()
    with source.cache(tmp_path).prepare(source.manifest(A), cancel=cancel) as prepared:
        cancel.set()
        with pytest.raises(CacheError):
            prepared.verify()


def test_claim_hints_stay_within_worker_message_bound_and_keep_recent_commits(tmp_path, source):
    cache = source.cache(tmp_path)
    hints = [f"{number:040x}" for number in range(171)]
    original = source.metadata[META + A + "?blobs=true"]
    for revision in hints:
        source.metadata[META + revision + "?blobs=true"] = dict(original, sha=revision)
        source.responses[f"{HF}/resolve/{revision}/{POLICY}"] = [b"abc"]
        use(cache, source.manifest(revision))
    assert set(cache.revisions()) == set(hints[1:])
    assert len(source.requests) == 1


def test_many_distinct_cached_digests_fit_a_worker_claim(tmp_path, source, site):
    from hashlib import sha256

    cache = source.cache(tmp_path / "cache")
    original = source.metadata[META + A + "?blobs=true"]
    for number in range(171):
        revision = f"{number:040x}"
        data = number.to_bytes(3, "big")
        entry = dict(original["siblings"][0], lfs={"size": 3, "sha256": sha256(data).hexdigest()})
        source.metadata[META + revision + "?blobs=true"] = dict(original, sha=revision, siblings=[entry])
        source.responses[f"{HF}/resolve/{revision}/{POLICY}"] = [data]
        use(cache, source.manifest(revision))
    hints = cache.cached_files()
    assert hints and claim(site.worker, *hints) == {}


def test_inflight_replacement_cannot_be_published_after_verified_bytes(tmp_path, source):
    root = tmp_path / "cache"
    cache = source.cache(root)

    def damaged():
        yield b"abc"
        partial, = root.iterdir()
        partial.unlink()
        partial.write_bytes(b"bad")

    source.responses[f"{HF}/resolve/{A}/{POLICY}"] = damaged()
    with pytest.raises(CacheError):
        use(cache, source.manifest(A))
    assert cache.revisions() == []
