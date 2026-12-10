"""R3: the round-2 fix for a step-log line over MAX_POLL_BYTES (1 MiB) sends that line whole in one poll answer, with
no upper bound: the poll reads to the next newline however far it is (by `chunk += more`, copying the growing
buffer each MiB: quadratic), and the testbed reads the whole answer into memory (communicate, json.loads), writes it
to live/ and reads it back whole in _trace. A model that writes one huge line into its step log (its working
folder is the run folder) makes one poll answer as large as that line: GBs to this computer's memory, or a poll that
cannot finish in CALL_TIMEOUT (three such, and _drain raises: no report at all). Kept small here (6 MiB)."""
import json, time
from testbed import remote_job


def test_one_poll_answer_is_not_bounded(tmp_path):
    log = tmp_path / "runs" / "00-baseline" / "trace.jsonl"
    log.parent.mkdir(parents=True)
    log.write_bytes(b'{"step": 0, "pad": "' + b"x" * (6 << 20) + b'"}\n')
    started = time.perf_counter()
    answer = remote_job.poll(tmp_path, {})
    took = time.perf_counter() - started
    size = len(json.dumps(answer))
    print(f"MAX_POLL_BYTES={remote_job.MAX_POLL_BYTES}; one poll answer is {size} bytes ({took:.2f} s)")
    assert size <= 2 * remote_job.MAX_POLL_BYTES


def test_a_line_still_being_written_is_read_to_its_end_on_every_poll(tmp_path, monkeypatch):
    log = tmp_path / "runs" / "00-baseline" / "trace.jsonl"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"x" * (6 << 20))  # no newline yet
    reads = []
    real_open = open

    class Counting:
        def __init__(self, handle):
            self.handle = handle
        def __enter__(self):
            return self
        def __exit__(self, *a):
            self.handle.close()
        def seek(self, *a):
            return self.handle.seek(*a)
        def read(self, n=-1):
            data = self.handle.read(n)
            reads.append(len(data))
            return data

    monkeypatch.setattr(remote_job, "open", lambda p, mode="r", *a, **k: Counting(real_open(p, mode, *a, **k)),
                        raising=False)
    for _ in range(3):
        remote_job.poll(tmp_path, {})
    print(f"bytes read from the step log in 3 polls that sent nothing: {sum(reads)}")
    assert sum(reads) <= 3 * remote_job.MAX_POLL_BYTES
