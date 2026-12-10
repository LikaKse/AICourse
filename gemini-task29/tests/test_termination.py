from __future__ import annotations

import unittest
from unittest import mock

import memory_guard


def ps_result(ok: bool, stdout: str = "", error: str | None = None):
    return memory_guard.CommandResult(
        ok, stdout, "", 0 if ok else 1, False, error
    )


def member(pid: int, stat: str = "S") -> dict:
    return {
        "pid": pid,
        "pgid": 100,
        "stat": stat,
        "command": "llama-cli",
        "zombie": stat.startswith("Z"),
    }


class TerminationTest(unittest.TestCase):
    @mock.patch.object(memory_guard, "_probe_group", return_value="absent")
    def test_absent_group(self, _probe) -> None:
        result = memory_guard.terminate_group(100)
        self.assertEqual(result.status, "already_exited")
        self.assertFalse(result.term_sent)

    @mock.patch.object(memory_guard, "_probe_group", return_value="permission")
    def test_probe_permission_is_failure(self, _probe) -> None:
        result = memory_guard.terminate_group(100)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="error")
    def test_probe_oserror_is_failure(self, _probe) -> None:
        result = memory_guard.terminate_group(100)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard, "_group_members", return_value=(True, (member(1, "Z"),), None)
    )
    def test_only_zombies_before_signal(self, _members, _probe) -> None:
        result = memory_guard.terminate_group(100)
        self.assertEqual(result.status, "already_exited")
        self.assertIn("zombies", result.detail)

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[(True, (member(1),), None), (True, (member(1, "Z"),), None)],
    )
    @mock.patch.object(memory_guard.os, "killpg")
    def test_sigterm_clears_group(self, killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "terminated")
        self.assertTrue(result.term_sent)
        self.assertFalse(result.kill_sent)
        self.assertIn("zombies", result.detail)

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard, "_group_members", return_value=(True, (member(1),), None)
    )
    @mock.patch.object(
        memory_guard.os, "killpg", side_effect=PermissionError("denied")
    )
    def test_sigterm_permission_is_failure(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[
            (True, (member(1),), None),
            (True, (member(1),), None),
            (True, (), None),
        ],
    )
    @mock.patch.object(memory_guard.os, "killpg")
    def test_sigkill_clears_group(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "terminated")
        self.assertTrue(result.kill_sent)

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[
            (True, (member(1),), None),
            (True, (member(1),), None),
            (True, (member(1),), None),
        ],
    )
    @mock.patch.object(memory_guard.os, "killpg")
    def test_living_members_remain(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "termination_failed")
        self.assertEqual(result.remaining, (1,))

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[(True, (member(1),), None), (False, (), "ps timeout")],
    )
    @mock.patch.object(memory_guard.os, "killpg")
    def test_ps_error_after_sigterm_is_failure(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard, "_group_members", return_value=(False, (), "ps failed")
    )
    def test_initial_ps_error_is_failure(self, _members, _probe) -> None:
        result = memory_guard.terminate_group(100)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[
            (True, (member(1),), None),
            (True, (member(1),), None),
            (False, (), "ps timeout after SIGKILL"),
        ],
    )
    @mock.patch.object(memory_guard.os, "killpg")
    def test_ps_error_after_sigkill_is_failure(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(memory_guard, "_probe_group", return_value="present")
    @mock.patch.object(
        memory_guard,
        "_group_members",
        side_effect=[(True, (member(1),), None), (True, (member(1),), None)],
    )
    @mock.patch.object(
        memory_guard.os, "killpg", side_effect=[None, ProcessLookupError("gone")]
    )
    def test_sigkill_process_lookup_is_terminated(self, _killpg, _members, _probe) -> None:
        result = memory_guard.terminate_group(100, timeout_s=0)
        self.assertEqual(result.status, "terminated")
        self.assertTrue(result.kill_sent)


class GroupMembersTest(unittest.TestCase):
    def test_parses_living_and_zombie_members(self) -> None:
        text = (
            "1 100 S /tmp/llama-cli\n"
            "2 100 Z /tmp/llama-cli\n"
            "3 200 S /tmp/llama-cli\n"
        )
        with mock.patch.object(
            memory_guard, "_run_command", return_value=ps_result(True, text)
        ):
            ok, members, error = memory_guard._group_members(100)
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual({item["pid"] for item in members}, {1, 2})
        self.assertTrue(members[1]["zombie"])

    def test_malformed_output_fails(self) -> None:
        with mock.patch.object(
            memory_guard, "_run_command", return_value=ps_result(True, "broken\n")
        ):
            ok, members, error = memory_guard._group_members(100)
        self.assertFalse(ok)
        self.assertIn("malformed", error or "")

    def test_ps_error_fails(self) -> None:
        with mock.patch.object(
            memory_guard,
            "_run_command",
            return_value=ps_result(False, error="ps failed"),
        ):
            ok, members, error = memory_guard._group_members(100)
        self.assertFalse(ok)
        self.assertEqual(error, "ps failed")


if __name__ == "__main__":
    unittest.main()
