import unittest

import redact_plan

ZONE = "Z1F75NUGYJVN3L"
LONG_ZONE = "Z0123456789ABCDEFGHIJ"


class ZoneIdTest(unittest.TestCase):
    """A hosted zone ID must not survive in any of the shapes a plan prints it in."""

    CASES = {
        "bare id": f'id = "{ZONE}"',
        "21-char id": f'zone = "{LONG_ZONE}"',
        "hostedzone path": f'id = "/hostedzone/{ZONE}"',
        "zone arn": f'arn = "arn:aws:route53:::hostedzone/{ZONE}"',
        "record id": f'id = "{ZONE}_www.example.com_A"',
        "quoted key": f'"zone_id" = "{ZONE}"',
        "list": f'private_zone_ids = ["{ZONE}", "{LONG_ZONE}"]',
    }

    def test_redacted_and_scan_clean(self):
        for name, line in self.CASES.items():
            with self.subTest(name):
                out = redact_plan.redact(line)
                self.assertNotIn(ZONE, out)
                self.assertNotIn(LONG_ZONE, out)
                self.assertIn("<ZONE_ID>", out)
                self.assertEqual(redact_plan.scan(out), [])

    def test_scan_flags_every_shape(self):
        for name, line in self.CASES.items():
            with self.subTest(name):
                self.assertTrue(redact_plan.scan(line))

    def test_uppercase_words_are_not_zone_ids(self):
        for text in ('"ZONE_ID_PLACEHOLDER"', "<ZONE_ID>", '"ZZZZZZZZZZZZ"', 'name = "zone-a"'):
            with self.subTest(text):
                self.assertEqual(redact_plan.redact(text), text)
                self.assertEqual(redact_plan.scan(text), [])


class UuidTest(unittest.TestCase):
    def test_both_cases(self):
        for uuid in ("1b6f6a79-0697-4fc3-aaba-0d98574d574b", "1B6F6A79-0697-4FC3-AABA-0D98574D574B"):
            with self.subTest(uuid):
                line = f'version_id = "{uuid}"'
                self.assertTrue(redact_plan.scan(line))
                out = redact_plan.redact(line)
                self.assertEqual(out, 'version_id = "<UUID>"')
                self.assertEqual(redact_plan.scan(out), [])


if __name__ == "__main__":
    unittest.main()
