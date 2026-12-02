"""离线行为验证：快照一致性、恢复、乱序、I/O 故障与并发发布。"""
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import hot_reload as hr


def config(version, model="deepseek-chat"):
    return {"version": version, "routes": {"chat-default": model}}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "committed_config.json"
        self.store = hr.ConfigStore(self.file, config(1))

    def test_restore_prefers_existing_file_over_bootstrap(self):
        self.store.apply(config(2, "qwen-max"))
        restored = hr.ConfigStore(self.file, config(1))
        self.assertEqual(restored.current.version, 2)
        self.assertEqual(json.loads(self.file.read_text())["version"], 2)

    def test_missing_file_without_bootstrap_refuses_startup(self):
        with self.assertRaises(hr.ConfigError):
            hr.ConfigStore(Path(self.tmp.name) / "missing.json")

    def test_corrupt_file_is_not_overwritten(self):
        self.file.write_text('{"version":')
        with self.assertRaises(hr.ConfigError):
            hr.ConfigStore(self.file, config(1))
        self.assertEqual(self.file.read_text(), '{"version":')

    def test_recovery_revalidates_against_current_catalog(self):
        self.store.apply(config(2, "qwen-max"))
        with self.assertRaises(hr.ConfigError):
            hr.ConfigStore(self.file, known_models={"deepseek-chat"})

    def test_duplicate_json_fields_refuse_recovery(self):
        self.file.write_text('{"version":1,"version":2,"routes":{"chat-default":"qwen-max"}}')
        with self.assertRaises(hr.ConfigError):
            hr.ConfigStore(self.file)

    def test_invalid_versions_are_rejected(self):
        before = self.file.read_bytes()
        for value in [0, -1, True, "2", 2.5, None]:
            with self.subTest(value=value):
                self.assertEqual(self.store.apply(config(value)).status, "rejected")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.store.current.version, 1)

    def test_invalid_shapes_and_references_are_rejected(self):
        examples = [None, [], {}, {"version": 2, "routes": []},
                    {"version": 2, "routes": {}},
                    {"version": 2, "routes": {"other": "qwen-max"}},
                    {"version": 2, "routes": {"chat-default": ["qwen-max"]}},
                    {"version": 2, "routes": {"chat-default": "qwen-maxx"}},
                    {"version": 2, "routes": {"chat-default": "qwen-max", "": "qwen-max"}},
                    dict(config(2), unexpected=True), dict(config(2), restores_version=2)]
        for raw in examples:
            with self.subTest(raw=raw):
                self.assertEqual(self.store.apply(raw).status, "rejected")
        self.assertEqual(self.store.current.version, 1)

    def test_snapshot_is_copied_and_immutable(self):
        raw = config(2, "qwen-max")
        self.store.apply(raw)
        raw["routes"]["chat-default"] = "deepseek-chat"
        self.assertEqual(self.store.current.routes["chat-default"], "qwen-max")
        with self.assertRaises(TypeError):
            self.store.current.routes["chat-default"] = "deepseek-chat"
        with self.assertRaises(AttributeError):
            self.store.current.version = 99

    def test_existing_request_retains_complete_old_snapshot(self):
        previous = self.store.current
        self.store.apply(config(2, "qwen-max"))
        self.assertEqual((previous.version, previous.routes["chat-default"]), (1, "deepseek-chat"))
        self.assertEqual((self.store.current.version, self.store.current.routes["chat-default"]), (2, "qwen-max"))

    def test_invalid_update_preserves_memory_and_disk(self):
        self.store.apply(config(2, "qwen-max"))
        before = self.file.read_bytes()
        self.assertEqual(self.store.apply(config(3, "qwen-maxx")).status, "rejected")
        self.assertEqual(self.store.current.version, 2)
        self.assertEqual(self.file.read_bytes(), before)

    def test_stale_and_conflicting_versions_are_rejected(self):
        self.store.apply(config(5, "qwen-max"))
        self.assertEqual(self.store.apply(config(2)).status, "rejected")
        self.assertEqual(self.store.apply(config(5)).status, "rejected")
        self.assertEqual(self.store.current.version, 5)

    def test_identical_retry_is_idempotent_without_write(self):
        with patch.object(hr, "atomic_write", side_effect=AssertionError("unexpected write")):
            self.assertEqual(self.store.apply(config(1)).status, "unchanged")

    def test_intentional_rollback_uses_new_version(self):
        old = self.store.current
        self.store.apply(config(2, "qwen-max"))
        self.assertEqual(self.store.restore_routes(old, 1).status, "rejected")
        self.assertEqual(self.store.restore_routes(old, 4).status, "applied")
        restored = hr.ConfigStore(self.file).current
        self.assertEqual((restored.version, restored.restores_version), (4, 1))
        self.assertEqual(dict(restored.routes), dict(old.routes))

    def test_fsync_failure_before_replace_preserves_old_file(self):
        before = self.file.read_bytes()
        with patch.object(hr.os, "fsync", side_effect=OSError("disk full")):
            result = self.store.apply(config(2, "qwen-max"))
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.store.current.version, 1)
        self.assertEqual(list(Path(self.tmp.name).glob(".config-*.tmp")), [])

    def test_replace_failure_preserves_old_file(self):
        before = self.file.read_bytes()
        with patch.object(hr.os, "replace", side_effect=OSError("replace denied")):
            result = self.store.apply(config(2, "qwen-max"))
        self.assertEqual(result.status, "failed")
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.store.current.version, 1)

    def test_failure_after_replace_requires_recovery(self):
        old_request = self.store.current
        with patch.object(hr, "_sync_directory", side_effect=OSError("directory sync failed")):
            result = self.store.apply(config(2, "qwen-max"))
        self.assertEqual(result.status, "recovery_required")
        with self.assertRaises(hr.RecoveryRequired):
            _ = self.store.current
        self.assertEqual(self.store.apply(config(3)).status, "recovery_required")
        self.assertEqual(old_request.version, 1)
        # 本次故障注入中 replace 已成功；这不是断电后的持久性证明。
        self.assertEqual(hr.ConfigStore(self.file).current.version, 2)

    def test_readers_do_not_wait_for_slow_persistence(self):
        entered, release = threading.Event(), threading.Event()
        real_write = hr.atomic_write
        def slow_write(path, snapshot):
            entered.set()
            if not release.wait(3):
                raise OSError("test timeout")
            real_write(path, snapshot)
        with patch.object(hr, "atomic_write", side_effect=slow_write):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                writer = pool.submit(self.store.apply, config(2, "qwen-max"))
                try:
                    self.assertTrue(entered.wait(2))
                    self.assertEqual(pool.submit(lambda: self.store.current.version).result(1), 1)
                finally:
                    release.set()
                self.assertEqual(writer.result(2).status, "applied")
        self.assertEqual(self.store.current.version, 2)

    def test_concurrent_late_writer_cannot_overwrite_newer_version(self):
        entered, release = threading.Event(), threading.Event()
        real_write = hr.atomic_write
        def held_write(path, snapshot):
            if snapshot.version == 3:
                entered.set()
                if not release.wait(3):
                    raise OSError("test timeout")
            real_write(path, snapshot)
        with patch.object(hr, "atomic_write", side_effect=held_write):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.store.apply, config(3, "qwen-max"))
                try:
                    self.assertTrue(entered.wait(2))
                    late = pool.submit(self.store.apply, config(2))
                finally:
                    release.set()
                self.assertEqual(first.result(2).status, "applied")
                self.assertEqual(late.result(2).status, "rejected")
        self.assertEqual(hr.ConfigStore(self.file).current.version, 3)

    def child(self, code, *args, flags=()):
        env = dict(os.environ, PYTHONPATH=str(Path(hr.__file__).parent))
        return subprocess.run([sys.executable, *flags, "-c", code, *args],
                              cwd=self.tmp.name, env=env, text=True,
                              capture_output=True, timeout=15, check=True)

    def test_fresh_process_recovers_committed_version(self):
        self.store.apply(config(2, "qwen-max"))
        result = self.child("import sys; from hot_reload import ConfigStore; print(ConfigStore(sys.argv[1]).current.version)", str(self.file))
        self.assertEqual(result.stdout.strip(), "2")

    def test_import_has_no_demo_or_file_side_effect(self):
        before = sorted(p.name for p in Path(self.tmp.name).iterdir())
        result = self.child("import hot_reload; print('import-ok')")
        self.assertEqual(result.stdout.strip(), "import-ok")
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), before)

    def test_demo_and_optimized_mode_have_same_results(self):
        run = "import asyncio; from hot_reload import demo; print('\\n'.join(asyncio.run(demo())))"
        normal = self.child(run).stdout
        optimized = self.child(run, flags=("-O",)).stdout
        self.assertEqual(normal, optimized)
        for expected in ["长请求 A 分片 20：v1", "新请求 B 分片 5：v2",
                         "发布无效 v3：拒绝", "收到迟到 v1：拒绝",
                         "重新加载：v2", "最终配置：v4 → deepseek-chat"]:
            self.assertIn(expected, normal)


if __name__ == "__main__":
    unittest.main()
