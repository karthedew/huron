"""Exercise the opt-in Polaris authorizer with signed company identities and real storage."""

import asyncio
import os
import time

import pytest

from tests.support.polaris import polaris_stack
from tests.support.polaris_adapter import Adapter
from tests.support.polaris_pilot import company
from tests.support.polaris_tools import engine_snapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("HURON_TEST_POLARIS_JAR"),
        reason="set HURON_TEST_POLARIS_JAR to the Huron-enabled Quarkus runner",
    ),
]


def test_polaris_checks_the_same_huron_role_for_each_icechunk_lease() -> None:
    """Verify real issue, renewal, denial and expiry using only disposable registrations."""
    with polaris_stack(storage=True) as stack, company(stack, tools=True) as pilot:
        trial = Adapter(pilot)
        with trial.services():
            reader = trial.tool("reader")
            writer = trial.tool("writer", write=True)
            assert trial.discover().raise_for_status().json()["items"] == [{"name": "grid"}]
            with trial.decisions():
                trial.tool("reader", write=True).assert_denied()
                trial.tool("neutral").assert_denied()
                asyncio.run(reader.issue())
            reader.assert_denied()
            with trial.decisions():
                snapshot = asyncio.run(engine_snapshot(trial.storage, writer))
                assert snapshot
                assert (
                    asyncio.run(engine_snapshot(trial.storage, reader, snapshot=snapshot))
                    == snapshot
                )
                write = asyncio.run(writer.issue())
                assert trial.sample(write, "PUT") == 200
                assert trial.sample(write, "PUT", sibling=True) == 403
                second = trial.tool("writer")
                read = asyncio.run(reader.issue())
                other = asyncio.run(second.issue())
                # RustFS can return the same session token for two distinct key pairs.
                if read.access_key_id == other.access_key_id:
                    pytest.fail("Distinct company subjects received an identical access key")
                if read.secret_access_key == other.secret_access_key:
                    pytest.fail("Distinct company subjects received an identical signing key")
                for issued in (read, other):
                    assert trial.sample(issued) == 200
                    assert trial.sample(issued, "PUT") == 403
                    assert trial.sample(issued, sibling=True) == 403

                lease = asyncio.run(reader.renew(read))
                start = time.monotonic()
                trial.revoke_reader()
                print(f"Reader grant removed within {time.monotonic() - start:.3f}s")
                assert trial.discover().status_code == 404
                reader.assert_denied()
                last = None
                while True:
                    code = trial.sample(lease)
                    elapsed = time.monotonic() - start
                    assert elapsed <= 15
                    if code == 400:
                        break
                    assert code == 200
                    last = elapsed
                    time.sleep(0.15)
                assert last is not None and time.time() >= lease.expires_at_ms / 1000
                control = asyncio.run(writer.issue())
                assert trial.sample(control) == 200
                print(f"Last storage success {last:.3f}s, first denial {elapsed:.3f}s, control OK")
                # Drain the most recent lease before reusing this prefix.
                time.sleep(max(0, control.expires_at_ms / 1000 - time.time()) + 0.2)
                assert trial.sample(control) == 400
                for moved in (False, True):
                    trial.replace_registration(moved=moved)
                    writer.assert_denied()
