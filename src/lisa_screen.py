# SPDX-License-Identifier: MIT
"""What the person sees in Terminal (docs /system/install, M1 Macs).

A step is one row: a mark that moves and a clock while it runs, a bar when its
size is known, a tick when it ends. No step is silent. A log, a dumb terminal
or NO_COLOR gets the same words, one line each and nothing that moves."""
import contextlib, errno, getpass, logging, os, pty, re, shutil, subprocess, sys, textwrap, threading, time, warnings

from lisa_preflight import Refused

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
GREEN, RED, CYAN, DIM, BOLD = "38;5;78", "38;5;203", "38;5;117", "38;5;245", "1"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PART = re.compile(r"(?:\[.*\]\s*)?(\d+(?:\.\d+)?)%(?!\.\.)")   # Asahi's, or the end of diskutil's own bar
MACOS, LISA = "38;5;75", "38;5;219"
APPLES = {"Apple_APFS_ISC": "Apple's startup files", "Apple_APFS_Recovery": "Apple's Recovery"}
GB = 10 ** 9


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def bar(share, width):
    """━━━━━━━╸──── in halves of a character."""
    halves = int(max(0, min(1, share)) * width * 2)
    full, half = divmod(halves, 2)
    return "━" * full + "╸" * half, "─" * (width - full - half)


def plain(words):
    """The tools' own words are for the log; these few say more than a clock."""
    if words.startswith(("Checking", "Verifying")):
        return "checking macOS's disk"
    return "moving macOS's files together" if words.startswith("Shrinking") else ""


def hidden(question):
    """A password, typed unseen or not at all."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(question)
        except getpass.GetPassWarning:
            raise Refused("This window cannot hide a password, so it was not asked for.", "Run the line in macOS's own Terminal.") from None


class Upstream:
    """What Asahi's steps and macOS's tools print, kept as the open row's
    bar and small words. It comes in pieces cut anywhere."""
    def __init__(self, screen):
        self.screen, self.kept = screen, ""

    def write(self, text):
        *whole, self.kept = re.split(r"[\r\n]|\x1b\[3G", self.kept + text)
        for piece in whole:
            self._take(ANSI.sub("", piece).strip(), True)
        self._take(ANSI.sub("", self.kept).strip(), False)
        return len(text)

    def _take(self, words, whole):
        if part := PART.match(words):
            self.screen.part(float(part[1]) / 100)
        elif whole and words and not words.startswith("["):
            self.screen.detail(plain(words))

    def flush(self):
        pass

    def isatty(self):
        return False


class Quiet:
    """Where no person looks: the same calls, and nothing said."""
    def start(self, text): pass
    say = error = start
    def done(self): pass
    def wait(self, text): return contextlib.nullcontext()
    def over(self): return contextlib.nullcontext()
    def password(self, question): return hidden(question + ": ")


class Screen:
    def __init__(self, out=None, every=0.1, now=time.monotonic):
        self.out, self.every, self.now = out or sys.stdout, every, now
        self.moving = self.out.isatty() and os.environ.get("TERM") not in (None, "", "dumb") and "NO_COLOR" not in os.environ
        self.text, self.lock = None, threading.RLock()

    # -- the row ----------------------------------------------------------

    def start(self, text):
        """A step begins, and the one before it is done."""
        self.done()
        logging.info(f"MSG: {text}")
        with self.lock:
            self.text, self.small, self.share, self.words, self.began = text, "", None, "", self.now()
            self.turn = 0
        if not self.moving:
            self._put(f"{text}\n")
            return
        self._put("\x1b[?25l")
        self._draw()
        self.ended = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(self.ended,), daemon=True)
        self.thread.start()

    def detail(self, words):
        with self.lock:
            self.small, self.share, self.words = words, None, ""

    def part(self, share, words=""):
        with self.lock:
            self.share, self.words = share, words

    def done(self, mark="✓", color=GREEN):
        if self.text is None:
            return
        if self.moving:
            self.ended.set()
            self.thread.join()
            took = self.now() - self.began
            clock_ = f"  {clock(took)}" if took >= 1 else ""
            self._put(f"\r\x1b[2K  {self._ink(color, mark)} {self._fit(self.text, len(clock_))}{self._ink(DIM, clock_)}\n\x1b[?25h")
        self.text = None

    def _run(self, ended):
        while not ended.wait(self.every):
            self.turn += 1
            self._draw()

    def _draw(self):
        with self.lock:
            columns = min(self._columns(), 100)
            time_ = clock(self.now() - self.began)
            line = f"  {self._ink(CYAN, SPIN[self.turn % len(SPIN)])} "
            room = columns - 5 - len(time_) - 2
            text = self._fit(self.text, columns - room)
            line += self._ink(BOLD, text)
            room -= len(text)
            if self.share is not None and room >= 16:
                beside = self.words or self.small
                tail = f" {self.share * 100:3.0f}%" + (f"  {beside}" if beside and room >= 20 + len(beside) else "")
                width = min(24, room - len(tail) - 2)
                full, rest = bar(self.share, width)
                line += f"  {self._ink(CYAN, full)}{self._ink(DIM, rest)}{tail}"
            elif self.small and room >= 12:
                line += "  " + self._ink(DIM, self.small[:room - 2])
            self._put(f"\r\x1b[2K{line}  {self._ink(DIM, time_)}")

    # -- the words --------------------------------------------------------

    def say(self, text):
        self.done()
        logging.info(f"MSG: {text}")
        self._put(f"  {text}\n")

    def error(self, text):
        self.done("✕", RED)
        logging.info(f"MSG: {text}")
        self._put(f"\n  {self._ink(RED, text)}\n")

    def show(self, lines):
        self.done()
        logging.info("MSG: " + "; ".join(lines))
        if any(len(line) + 2 >= self._columns() for line in lines):
            # A row's own columns, one under the other.
            lines = [("" if at == 0 else " ") + field for line in lines for at, field in enumerate(re.split(r"\s{2,}", line.strip()))]
        self._put("".join(f"  {line}\n" for line in lines))

    @contextlib.contextmanager
    def wait(self, text):
        """A slow part: the open row's small words, or a row of its own."""
        if self.text is None:
            self.start(text)
            try:
                yield
            except BaseException:
                self.done("✕", RED)
                raise
            self.done()
            return
        before = self.small
        self.detail(text)
        if not self.moving:
            self._put(f"{text}\n")
        yield
        self.detail(before)

    @contextlib.contextmanager
    def over(self):
        """Asahi's steps print into the row and not over it."""
        with contextlib.redirect_stdout(Upstream(self)):
            yield

    @staticmethod
    def _read(terminal):
        try:
            return os.read(terminal, 4096)
        except OSError as error:   # how Linux ends a terminal; macOS reads nothing
            if error.errno != errno.EIO:
                raise
            return b""

    def follow(self, args):
        """Run one of macOS's tools with its own progress in the row. It
        draws a bar only for a terminal, so it gets one."""
        logging.debug(f"follow: {args!r}")
        ours, theirs = pty.openpty()
        said, up = b"", Upstream(self)
        try:
            try:
                tool = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=theirs, stderr=theirs)
            finally:
                os.close(theirs)
            try:
                while some := self._read(ours):
                    said += some
                    up.write(some.decode(errors="replace"))
                code = tool.wait()
            except BaseException:
                tool.kill()   # as subprocess.run does
                tool.wait()
                raise
        finally:
            os.close(ours)
        logging.debug(f"process output: {said}")
        if code:
            raise subprocess.CalledProcessError(code, args, said)

    # -- pages --------------------------------------------------------------

    def disk(self, now, later, names):
        """The disk before and after: a picture, then every partition."""
        self.done()
        after = {row["uuid"]: row for row in later if row["uuid"]}
        lisa = sum(row["size"] for row in later if not row["uuid"])
        width, whole = min(48, self._columns() - 10), sum(row["size"] for row in now)
        mine = min(width - 1, max(1, round(lisa / whole * width))) if lisa else 0
        if self.moving:
            self._put(f"\n  Now    {self._ink(MACOS, '█' * width)}\n  After  {self._ink(MACOS, '█' * (width - mine))}{self._ink(LISA, '█' * mine)}\n"
                      f"         {self._ink(MACOS, '■')} macOS   {self._ink(LISA, '■')} Lisa\n")
        lines, narrow = [f"{'':<24}{'now':>12}{'after':>12}"], []
        for row in now + [row for row in later if not row["uuid"]]:
            name = names.get(row["uuid"]) or row.get("name") or APPLES.get(row["type"], row["type"])
            sizes = (row["size"], after[row["uuid"]]["size"]) if row["uuid"] else (None, row["size"])
            lines.append(f"{name:<24}" + "".join(f"{'-' if size is None else f'{size / GB:.1f} GB':>12}" for size in sizes))
            words = ("now", "after") if row["uuid"] else (None, "new")
            narrow += self._wrap(name, 2) + [f"  {word:<6}{size / GB:9.1f} GB" for word, size in zip(words, sizes) if word]
        logging.info("MSG: " + "; ".join(lines))
        if max(map(len, lines)) + 2 >= self._columns() or len({len(line) for line in lines}) > 1:
            lines = narrow   # a name too long for its column would push the sizes off theirs
        self._put("\n" + "".join(f"  {line}\n" for line in lines))

    def prompt(self, question):
        """The question, broken between words; its last line waits for the answer."""
        self.done()
        *rows, last = self._wrap(question.rstrip(), 8) or [""]   # and room for a short answer
        self._put("\n")
        for at, row in enumerate(rows):
            self._put(f"{'  ' if at else self._ink('1;37', '»') + ' '}{self._ink('1;36', row)}\n")
        return f"{'  ' if rows else self._ink('1;37', '»') + ' '}{self._ink('1;36', last)}{question[len(question.rstrip()):]}"

    def password(self, question):
        return hidden(self.prompt(question + ": "))

    def page(self, text):
        """Words that stand alone in the window; *these* are bold."""
        self.done()
        text = re.sub(r"\*(.+?)\*", lambda m: self._ink(BOLD, m[1]), text)
        self._put(("\x1b[2J\x1b[H" if self.moving else "") + text)

    # -- the terminal -----------------------------------------------------

    def _columns(self):
        return shutil.get_terminal_size((80, 24)).columns

    def _wrap(self, text, taken):
        return textwrap.wrap(text, max(8, min(self._columns(), 100) - taken - 1))

    def _fit(self, text, taken):
        room = max(8, min(self._columns(), 100) - taken - 6)
        return text if len(text) <= room else text[:room - 1] + "…"

    def _ink(self, color, text):
        return f"\x1b[{color}m{text}\x1b[0m" if self.moving and text else text

    def _put(self, text):
        with self.lock:
            self.out.write(text)
            self.out.flush()


def left(done, total, seconds):
    """What a download says beside its bar."""
    words = f"{done / GB:.1f} of {total / GB:.1f} GB"
    if seconds >= 3 and 0 < done < total:
        rest = seconds * (total - done) / done
        words += f", {int(rest) + 1} s left" if rest < 60 else f", {round(rest / 60)} min left"
    return words
