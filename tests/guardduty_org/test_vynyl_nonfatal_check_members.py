"""VYNYL patch #2: a member that is still associating must not fail the deployment.

GuardDuty organization auto-enable enrolls accounts that are not yet members in the background,
so `verify_and_update_members` logs them and updates only the confirmed members instead of raising.
No AWS calls are made: the GuardDuty client is a fake.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import ModuleType

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lambda_module import load_lambda_module  # noqa: E402
from member_batches_fake import FakeMemberApi, account_ids, account_records  # noqa: E402

SRC = "aws_sra_examples/solutions/guardduty/guardduty_org/lambda/src"
REGION = "us-east-2"


@pytest.fixture
def guardduty(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = load_lambda_module(SRC, "guardduty", "sra_guardduty_org_guardduty")
    monkeypatch.setattr(module, "sleep", lambda seconds: None)
    return module


class FakeRegionalGuardDuty:
    def __init__(self, region: str) -> None:
        self.region = region
        self.update_member_detectors = FakeMemberApi(lambda call, ids: [], "AccountIds")

    def list_detectors(self) -> dict:
        return {"DetectorIds": [f"detector-{self.region}"]}


class FakeSession:
    def __init__(self) -> None:
        self.clients: dict = {}

    def client(self, service: str, region_name: str, **kwargs: object) -> FakeRegionalGuardDuty:
        return self.clients.setdefault(region_name, FakeRegionalGuardDuty(region_name))


def run_with_missing(guardduty: ModuleType, monkeypatch: pytest.MonkeyPatch, missing: list) -> FakeSession:
    monkeypatch.setattr(guardduty, "check_members", lambda client, detector_id, accounts: missing)
    session = FakeSession()
    guardduty.verify_and_update_members(session, [REGION], account_records(3), account_ids(3), {})
    return session


def test_verify_and_update_members_proceeds_when_members_missing(guardduty: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    session = run_with_missing(guardduty, monkeypatch, account_records(3)[:1])
    calls = session.clients[REGION].update_member_detectors.calls
    assert [call["account_ids"] for call in calls] == [account_ids(3)[1:]]


def test_verify_and_update_members_logs_warning_for_missing_members(
    guardduty: ModuleType, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="sra"):
        run_with_missing(guardduty, monkeypatch, account_records(3)[:1])
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert any(account_ids(1)[0] in message and REGION in message for message in warnings)


def test_verify_and_update_members_skips_update_when_all_missing(guardduty: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    session = run_with_missing(guardduty, monkeypatch, account_records(3))
    assert session.clients[REGION].update_member_detectors.calls == []
