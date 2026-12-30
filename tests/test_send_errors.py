import unittest

from send_errors import ERROR_CODES, classify_error, error_text


class SendErrorTests(unittest.TestCase):
    def test_classify_cli_failures(self):
        cases = {
            "cli_credits": ["ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue."],
            "cli_locked": ["ERROR: thread 123 already has an active writer", "thread-store conflict"],
            "cli_provider": ['thread/resume failed: {"type":"modelProviderNotConfigured"}',
                             'ERROR: Session uses "custom", which is no longer configured.'],
            "cli_untrusted": ["Not inside a trusted directory and --skip-git-repo-check was not specified."],
            "cli_auth": ["ERROR: unexpected status 401 Unauthorized",
                         "ERROR: Your access token could not be refreshed because your refresh token was already used."],
            "cli_quota": ["ERROR: You've hit your usage limit.", "ERROR: unexpected status 429 Too Many Requests",
                          'ERROR: {"codexErrorInfo":"usageLimitExceeded"}'],
            "cli_network": ["ERROR: stream disconnected before completion: error sending request for url"],
            "cli_model": ["ERROR: The 'gpt-example' model is not supported when using Codex with a ChatGPT account.",
                          'ERROR: {"code":"model_not_found"}'],
            "cli_permission": ["Error: Permission denied (os error 13)", "ERROR: unexpected status 403 Forbidden"],
            "cli_session": ["No saved session found with ID 123.", "ERROR: no rollout found for thread id 123"],
            "cli_config": ["Error loading configuration: TOML parse error", "error: unexpected argument '--foo' found"],
            "cli_unknown": ["", "   ", "ERROR: unexpected failure", "exit code 40123"],
        }
        self.assertEqual(ERROR_CODES, set(cases))
        for code, samples in cases.items():
            for sample in samples:
                with self.subTest(sample=sample):
                    self.assertEqual(classify_error(sample), code)

    def test_prioritize_last_error_over_prompt_commands_and_warnings(self):
        transcript = ("OpenAI Codex\nuser\nthread-store conflict\nERROR: modelProviderNotConfigured\n"
                      "exec\n/bin/bash -lc 'echo usage limit'\n"
                      "2026-01-01T00:00:00Z WARN codex: permission denied\n")
        self.assertEqual(classify_error(transcript + "ERROR: unexpected failure"), "cli_unknown")
        self.assertEqual(classify_error(transcript + "\x1b[31mERROR:\x1b[0m 401 Unauthorized\r\n"
                                        "WARNING: stream disconnected"), "cli_auth")
        self.assertEqual(classify_error("user\nplease fix this thread-store conflict"), "cli_unknown")
        self.assertEqual(classify_error("ERROR: timed out\nERROR: thread already has an active writer"),
                         "cli_locked")
        self.assertEqual(classify_error("user\n" + "a" * 100000 + "\nERROR: thread/resume failed:\n"
                                        '{"type":"modelProviderNotConfigured"}'), "cli_provider")

    def test_only_fixed_codes_and_translations_leave_classifier(self):
        secret = "do-not-log-user-or-token"
        code = classify_error("ERROR: " + secret + " 401 Unauthorized")
        self.assertEqual(code, "cli_auth")
        for lang in ("zh", "en"):
            self.assertEqual(error_text(secret, lang), error_text("cli_unknown", lang))
            self.assertIn("config.toml", error_text("cli_provider", lang))
            for key in ERROR_CODES:
                value = error_text(key, lang)
                self.assertTrue(value)
                self.assertNotIn(secret, value)
                self.assertNotIn("\n", value)
                self.assertEqual(value.isascii(), lang == "en" and "’" not in value)
