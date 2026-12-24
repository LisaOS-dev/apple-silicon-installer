# SPDX-License-Identifier: MIT
"""What the person reads at the one step only they can do."""
import contextlib, hashlib, io, pathlib, re, subprocess, sys, types, unittest, unittest.mock
SRC = pathlib.Path(__file__).parent.parent / "src"
sys.path.insert(0, str(SRC))
import lisa_last_step, lisa_screen

SCRIPT = (SRC / "step2" / "step2.sh").read_text()
# The upstream script's own commands, every line that is no message.
COMMANDS = "74c8be14ccb086a53acbe896be784eebad2221de007037a68bdd00610622a176"

class BeforeTheRestart(unittest.TestCase):
    def test_it_says_the_step_and_what_to_do_when_it_goes_wrong(self):
        said, acts = io.StringIO(), []
        with contextlib.redirect_stdout(said):
            lisa_last_step.say(lisa_screen.Screen(), "Lisa 12345678", lambda: acts.append("enter"), lambda: acts.append("off"))
        text = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", said.getvalue()).split())
        self.assertEqual(acts, ["enter", "off"])
        for words in ("hold the power button", "Lisa 12345678", "macOS name and password", "run the same line again", "macOS is unchanged", "Take a photo"):
            self.assertIn(words, text)
        for words in ("'p' option", "bootloop", "Asahi", "VGID", "UUID"):
            self.assertNotIn(words, text)

class InRecovery(unittest.TestCase):
    def test_only_the_words_are_ours(self):
        kept = "\n".join(l.strip() for l in SCRIPT.splitlines() if l.strip() and not re.match(r"\s*(echo\b|#)", l))
        self.assertEqual(hashlib.sha256(kept.encode()).hexdigest(), COMMANDS)
        subprocess.run(["bash", "-n", str(SRC / "step2" / "step2.sh")], check=True)

    def test_a_person_can_read_it(self):
        said = "\n".join(re.findall(r'^\s*echo "(.*)"$', SCRIPT, re.M))
        for words in ("Phew", "1TR", "One True", "bless failed", "bputil failed", "kmutil failed", "recoveryOS", "VGID"):
            self.assertNotIn(words, said)
        self.assertIn("macOS keeps its own security", said)
        self.assertTrue(all(len(l) < 78 for l in said.splitlines()))


class TheHold(unittest.TestCase):
    """The first M1 iMac, 24 December 2026: tapped and then held, the button
    twice opened a Recovery that does not allow the last step."""

    def test_every_page_says_one_press_from_the_first_touch(self):
        pages = [lisa_last_step.STEPS, *SCRIPT.split("shutdown -h now")[:2]]
        for page in pages:
            flat = " ".join(re.sub(r'echo|["*]', " ", page).split())
            self.assertIn("from the first touch", flat)
            self.assertIn("tap", flat)
            self.assertIn("25 seconds", flat)
            self.assertNotIn("10 seconds", flat)
            self.assertIn("Loading startup options", flat)
