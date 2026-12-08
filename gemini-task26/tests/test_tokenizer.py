import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from day26_tokenizer import (
    MAX_TOKENIZER_STDOUT_BYTES,
    TOKENIZER_ENV,
    TOKENIZER_SCHEMA_VERSION,
    TokenizerError,
    count_prompt_tokens,
    manifest_errors,
    sha256_file,
    verify_manifest,
)


def write_stub(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def inputs(root: Path):
    model = root / "model.gguf"
    prompt = root / "prompt.txt"
    tokenizer = write_stub(root / "tokenizer", "#!/bin/sh\nexit 0\n")
    model.write_bytes(b"model")
    prompt.write_text("hello", encoding="utf-8")
    return tokenizer, model, prompt, sha256_file(model)


class FakePopen:
    def __init__(self, stdout=b"", stderr=b"", returncode=0, hang=False):
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.returncode = returncode
        self.pid = 999999
        self.hang = hang
        self.killed = False

    def poll(self):
        return None if self.hang and not self.killed else self.returncode

    def wait(self, timeout=None):
        if self.hang and not self.killed:
            raise subprocess.TimeoutExpired("fake", timeout)
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def fake_popen(stdout=b"", stderr=b"", returncode=0, hang=False):
    return lambda command, **kwargs: FakePopen(
        stdout, stderr, returncode, hang
    )


class TokenizerTest(unittest.TestCase):
    def test_invalid_utf8_manifest_is_controlled_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_bytes(b"\xff\xfe")
            with self.assertRaises(TokenizerError):
                from day26_tokenizer import load_manifest

                load_manifest(path)

    def test_sha256_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "file.bin"
            path.write_bytes(b"day26")
            self.assertEqual(
                sha256_file(path),
                hashlib.sha256(b"day26").hexdigest(),
            )

    def test_native_contract_and_bracket_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            seen = {}

            def popen(command, **kwargs):
                seen["command"] = command
                seen["kwargs"] = kwargs
                return FakePopen(b"[11, 22, 33]\n")

            count = count_prompt_tokens(
                tokenizer_binary=tokenizer,
                model_file=model,
                prompt_file=prompt,
                trusted_binary_sha256=sha256_file(tokenizer),
                expected_model_sha256=model_hash,
                popen=popen,
            )
            self.assertEqual(count, 3)
            self.assertEqual(
                seen["command"],
                [str(tokenizer), "-m", str(model), "-f", str(prompt), "--ids"],
            )
            self.assertEqual(seen["kwargs"]["env"], dict(TOKENIZER_ENV))
            self.assertNotIn("shell", seen["kwargs"])
            self.assertEqual(seen["kwargs"]["stdin"], subprocess.DEVNULL)

    def test_one_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            self.assertEqual(
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(b"[42]\n"),
                ),
                1,
            )

    def test_empty_and_bad_outputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            for stdout in (
                b"[]\n",
                b"",
                b"1, 2\n",
                b"[1]\nwarning\n",
                b"[1, x]\n",
                b"[1,,2]\n",
                b"[-1]\n",
                b"[1\n",
            ):
                with self.subTest(stdout=stdout):
                    with self.assertRaises(TokenizerError):
                        count_prompt_tokens(
                            tokenizer_binary=tokenizer,
                            model_file=model,
                            prompt_file=prompt,
                            trusted_binary_sha256=sha256_file(tokenizer),
                            expected_model_sha256=model_hash,
                            popen=fake_popen(stdout),
                        )

    def test_nonzero_exit_and_stderr_are_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            with self.assertRaises(TokenizerError) as caught:
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(
                        b"[1,2]\n", b"bad tokenizer\n", 7
                    ),
                )
            self.assertIn("tokenizer_exit_7", str(caught.exception))
            self.assertIn("bad tokenizer", str(caught.exception))

    def test_timeout_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            with self.assertRaises(TokenizerError) as caught:
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(b"", b"", hang=True),
                    timeout=0.1,
                )
            self.assertIn("timeout", str(caught.exception))

    def test_oversized_stdout_stderr_and_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            huge = b"[" + b"1," * (MAX_TOKENIZER_STDOUT_BYTES // 2) + b"1]"
            for stdout, stderr, expected in (
                (huge, b"", "tokenizer_output_too_large"),
                (b"[1]\n", b"x" * (MAX_TOKENIZER_STDOUT_BYTES + 1), "tokenizer_stderr_too_large"),
                (huge, b"x" * (MAX_TOKENIZER_STDOUT_BYTES + 1), "tokenizer_output_too_large"),
            ):
                with self.subTest(expected=expected):
                    with self.assertRaises(TokenizerError) as caught:
                        count_prompt_tokens(
                            tokenizer_binary=tokenizer,
                            model_file=model,
                            prompt_file=prompt,
                            trusted_binary_sha256=sha256_file(tokenizer),
                            expected_model_sha256=model_hash,
                            popen=fake_popen(stdout, stderr),
                        )
                    self.assertIn(expected, str(caught.exception))

    def test_missing_tokenizer_model_and_anchors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            cases = [
                dict(
                    tokenizer_binary=root / "missing-tokenizer",
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256="0" * 64,
                    expected_model_sha256=model_hash,
                ),
                dict(
                    tokenizer_binary=tokenizer,
                    model_file=root / "missing.gguf",
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                ),
                dict(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=None,
                    expected_model_sha256=model_hash,
                ),
                dict(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256="0" * 64,
                    expected_model_sha256=model_hash,
                ),
                dict(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256="0" * 64,
                ),
            ]
            for kwargs in cases:
                with self.subTest(kwargs=kwargs):
                    with self.assertRaises(TokenizerError):
                        count_prompt_tokens(
                            **kwargs, popen=fake_popen(b"[1]\n")
                        )

    def test_invalid_utf8_streams(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            with self.assertRaises(TokenizerError):
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(b"\xff\xfe", b""),
                )
            self.assertEqual(
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(b"[1]\n", b"\xff\xfe"),
                ),
                1,
            )

    def test_correct_stdout_with_normal_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer, model, prompt, model_hash = inputs(root)
            self.assertEqual(
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=model_hash,
                    popen=fake_popen(b"[1, 2, 3]\n", b"warning\n"),
                ),
                3,
            )

    def test_paths_with_spaces_and_shell_metacharacters_are_arguments(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tokenizer = write_stub(
                root / "tok enizer; echo hacked", "#!/bin/sh\nexit 0\n"
            )
            model = root / "model file; touch hacked.gguf"
            prompt = root / "prompt file; echo hacked.txt"
            model.write_bytes(b"model")
            prompt.write_text("hello", encoding="utf-8")
            seen = {}

            def popen(command, **kwargs):
                seen["command"] = command
                return FakePopen(b"[1, 2]\n")

            self.assertEqual(
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=sha256_file(model),
                    popen=popen,
                ),
                2,
            )
            self.assertEqual(
                seen["command"],
                [str(tokenizer), "-m", str(model), "-f", str(prompt), "--ids"],
            )

    def test_tokenizer_environment_is_isolated(self):
        self.assertEqual(TOKENIZER_ENV["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
        for key in ("DYLD_INSERT_LIBRARIES", "LLAMA_TEST", "GGML_TEST"):
            self.assertNotIn(key, TOKENIZER_ENV)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            prompt = root / "prompt.txt"
            model.write_bytes(b"model")
            prompt.write_text("hello", encoding="utf-8")
            tokenizer = write_stub(
                root / "tokenizer",
                "#!/usr/bin/env python3\n"
                "import os, sys\n"
                "bad = ['DYLD_INSERT_LIBRARIES', 'LLAMA_TEST', 'GGML_TEST']\n"
                "if any(k in os.environ for k in bad): sys.exit(9)\n"
                "print('[1, 2, 3]')\n",
            )
            old = dict(os.environ)
            try:
                os.environ["DYLD_INSERT_LIBRARIES"] = "bad"
                os.environ["LLAMA_TEST"] = "bad"
                os.environ["GGML_TEST"] = "bad"
                self.assertEqual(
                    count_prompt_tokens(
                        tokenizer_binary=tokenizer,
                        model_file=model,
                        prompt_file=prompt,
                        trusted_binary_sha256=sha256_file(tokenizer),
                        expected_model_sha256=sha256_file(model),
                    ),
                    3,
                )
            finally:
                os.environ.clear()
                os.environ.update(old)

    def test_symlink_tokenizer_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            prompt = root / "prompt.txt"
            model.write_bytes(b"model")
            prompt.write_text("x", encoding="utf-8")
            real = write_stub(root / "real-tokenizer", "#!/bin/sh\nexit 0\n")
            link = root / "tokenizer-link"
            link.symlink_to(real)
            with self.assertRaises(TokenizerError):
                count_prompt_tokens(
                    tokenizer_binary=link,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(real),
                    expected_model_sha256=sha256_file(model),
                    popen=fake_popen(b"[1]\n"),
                )

    def test_tokenizer_change_during_execution_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            prompt = root / "prompt.txt"
            model.write_bytes(b"model")
            prompt.write_text("x", encoding="utf-8")
            tokenizer = write_stub(root / "tokenizer", "#!/bin/sh\nexit 0\n")
            trusted = sha256_file(tokenizer)

            def popen(*_args, **_kwargs):
                tokenizer.write_text("#!/bin/sh\nexit 0\n# changed\n")
                return FakePopen(b"[1]\n")

            with self.assertRaises(TokenizerError):
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=trusted,
                    expected_model_sha256=sha256_file(model),
                    popen=popen,
                )

    def _run_real_script(self, script_body, *, timeout=5.0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            prompt = root / "prompt.txt"
            pidfile = root / "pid"
            model.write_bytes(b"model")
            prompt.write_text("x", encoding="utf-8")
            body = (
                f"#!{sys.executable}\n"
                "import os, sys, time\n"
                f"open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
                + script_body
            )
            tokenizer = write_stub(root / "tokenizer", body)
            try:
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=prompt,
                    trusted_binary_sha256=sha256_file(tokenizer),
                    expected_model_sha256=sha256_file(model),
                    timeout=timeout,
                )
            except TokenizerError as exc:
                return str(exc), (
                    int(pidfile.read_text()) if pidfile.is_file() else None
                )
            return None, (
                int(pidfile.read_text()) if pidfile.is_file() else None
            )

    def test_real_process_is_terminated_on_stdout_limit(self):
        error, pid = self._run_real_script(
            "sys.stdout.buffer.write(b'[' + b'1,' * 5000000 + b'1]')\n"
            "time.sleep(10)\n"
        )
        self.assertIn("tokenizer_output_too_large", error)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_real_process_is_terminated_on_stderr_limit(self):
        error, pid = self._run_real_script(
            "sys.stdout.write('[1]')\n"
            "sys.stderr.buffer.write(b'x' * 9000000)\n"
            "time.sleep(10)\n"
        )
        self.assertIn("tokenizer_stderr_too_large", error)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_real_process_timeout_is_terminated(self):
        error, pid = self._run_real_script("time.sleep(10)\n", timeout=1.0)
        self.assertIn("tokenizer_timeout", error)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_large_stderr_below_limit_does_not_deadlock(self):
        error, _ = self._run_real_script(
            "sys.stdout.write('[1]')\n"
            "sys.stderr.buffer.write(b'x' * 1000000)\n"
        )
        self.assertIsNone(error)

    def test_self_signed_manifest_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            model.write_bytes(b"model")
            tokenizer = write_stub(root / "tokenizer", "#!/bin/sh\nexit 0\n")
            manifest = {
                "schema_version": TOKENIZER_SCHEMA_VERSION,
                "model_id": "m",
                "model_revision": "r",
                "model_file_sha256": [sha256_file(model)],
                "tokenizer_name": "attacker",
                "tokenizer_version": "1",
                "tokenizer_binary_sha256": sha256_file(tokenizer),
            }
            mp = root / "manifest.json"
            mp.write_text(json.dumps(manifest), encoding="utf-8")
            with mock.patch(
                "day26_tokenizer.TRUSTED_TOKENIZER_BINARY_SHA256", None
            ):
                with self.assertRaises(TokenizerError):
                    verify_manifest(
                        mp,
                        model_cfg={"model_id": "m", "revision": "r"},
                        model_file_hashes=[sha256_file(model)],
                        tokenizer_binary=tokenizer,
                    )
            with self.assertRaises(TokenizerError):
                count_prompt_tokens(
                    tokenizer_binary=tokenizer,
                    model_file=model,
                    prompt_file=mp,
                    trusted_binary_sha256=None,
                    expected_model_sha256=sha256_file(model),
                    popen=fake_popen(b"[1]\n"),
                )

    def test_changed_tokenizer_and_manifest_still_need_external_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            model.write_bytes(b"model")
            tokenizer = write_stub(root / "tokenizer", "#!/bin/sh\nexit 0\n")
            old_anchor = "a" * 64
            manifest = {
                "schema_version": TOKENIZER_SCHEMA_VERSION,
                "model_id": "m",
                "model_revision": "r",
                "model_file_sha256": [sha256_file(model)],
                "tokenizer_name": "attacker",
                "tokenizer_version": "2",
                "tokenizer_binary_sha256": sha256_file(tokenizer),
            }
            errors = manifest_errors(
                manifest,
                model_cfg={"model_id": "m", "revision": "r"},
                model_file_hashes=[sha256_file(model)],
                tokenizer_binary=tokenizer,
                trusted_binary_sha256=old_anchor,
            )
            self.assertIn("tokenizer_binary_manifest_not_trusted", errors)
            self.assertIn("tokenizer_binary_not_trusted", errors)

    def test_manifest_binds_model_revision_and_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            model.write_bytes(b"model")
            model_hash = sha256_file(model)
            tokenizer = write_stub(root / "tokenizer", "#!/bin/sh\nexit 0\n")
            manifest = {
                "schema_version": TOKENIZER_SCHEMA_VERSION,
                "model_id": "qwen2.5-1.5b-q4_k_m",
                "model_revision": "rev",
                "model_file_sha256": [model_hash],
                "tokenizer_name": "qwen",
                "tokenizer_version": "1",
                "tokenizer_binary_sha256": sha256_file(tokenizer),
            }
            manifest_path = root / "tokenizer.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            model_cfg = {
                "model_id": "qwen2.5-1.5b-q4_k_m",
                "revision": "rev",
            }
            with mock.patch(
                "day26_tokenizer.TRUSTED_TOKENIZER_BINARY_SHA256",
                sha256_file(tokenizer),
            ):
                verified = verify_manifest(
                    manifest_path,
                    model_cfg=model_cfg,
                    model_file_hashes=[model_hash],
                    tokenizer_binary=tokenizer,
                )
            self.assertEqual(verified["tokenizer_name"], "qwen")
            wrong_revision = dict(manifest, model_revision="other")
            self.assertIn(
                "model_revision",
                manifest_errors(
                    wrong_revision,
                    model_cfg=model_cfg,
                    model_file_hashes=[model_hash],
                    tokenizer_binary=tokenizer,
                    trusted_binary_sha256=sha256_file(tokenizer),
                ),
            )
            wrong_binary = dict(manifest, tokenizer_binary_sha256="0" * 64)
            self.assertIn(
                "tokenizer_binary_manifest_not_trusted",
                manifest_errors(
                    wrong_binary,
                    model_cfg=model_cfg,
                    model_file_hashes=[model_hash],
                    tokenizer_binary=tokenizer,
                    trusted_binary_sha256=sha256_file(tokenizer),
                ),
            )


if __name__ == "__main__":
    unittest.main()
