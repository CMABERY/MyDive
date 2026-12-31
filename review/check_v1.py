"""Offline behavior checks for MyDive v1. Run: python3 review/check_v1.py   (add a word to run only matching checks)

Nothing here touches Tern, a model, the network or the real thread: state is temporary and outside commands are blocked.
Everything below is a SIMULATION. The real Tern, Claude and Codex runs are recorded in review/v1-evidence.txt.

What changed from the December 30 review version, and why:
- The pretend terminal now has windows, panes, message boxes drawn like Claude's and Codex's, and a keyboard of mine.
  Before, it returned one fixed line of text, so it could not show whether my own Enter still works.
- "Explicit send for a single draft runs once" expected MyDive to press Enter after "Send it". In v1 only I do, so it became two
  checks: nothing MyDive can run sends it, AND my own Enter sends exactly that draft once.
- "Windows hook accepts the same approval at most once" expected one delivery. v1 never messages for me, so it is now zero.
- The other 18 keep their meaning. Several also gained a second half, for example that my edited text is still there afterwards.
"""
import ast, io, json, os, re, runpy, sys, textwrap, time
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

PROGRAM = Path(__file__).resolve().parents[1] / "mydive"
results, cases = [], []
ONLY = " ".join(sys.argv[1:]).lower()
RULE = "\x1b[0;38;5;244m" + "─" * 80 + "\x1b[m"


class Pane:
    def __init__(s, id, title, agent="claude", window="2", tab=1):
        s.id, s.title, s.agent, s.window, s.tab = id, title, agent, window, tab
        s.text, s.sent, s.history, s.busy, s.dialog, s.closed, s.sid, s.quiet = "", [], [], False, None, False, None, 9000

    def draw(s):
        out = [f"earlier line {i}" for i in range(3)] + s.history
        if s.agent == "shell":
            return "\n".join(out + ["~/work main", "❯ " + s.text])
        if s.dialog:
            return "\n".join(out + [RULE, " Bash command", " " + s.dialog, " ❯ 1. Yes", "   2. No", " esc to cancel"])
        body = s.text or ("\x1b[0;2mTry \"fix lint errors\"\x1b[m" if s.agent == "claude" else "\x1b[0;2mAsk Codex to do anything\x1b[m")
        rows = [w for line in body.split("\n") for w in (textwrap.wrap(line, 76, drop_whitespace=False) or [""])] if s.text else [body]
        busy = " · esc to interrupt" if s.busy else ""
        if s.agent == "claude":
            return "\n".join(out + [RULE[:-3] + f" {s.title} ─\x1b[m", "❯\u00a0" + "\n  ".join(rows), RULE, "  auto mode on" + busy])
        return "\n".join(out) + "\n" + RULE + "".join((("\x1b[0;1m›\x1b[m " if i == 0 else "  ") + r).ljust(80) for i, r in enumerate(rows)) + RULE + "  GPT-6.3 Astra" + busy


class Demo:
    """A pretend Tern with two windows, my keyboard, and helpers that report back the way the real ones do."""

    def __init__(self, root):
        self.root, self.events, self.fail_after, self.open_seats, self.fast_saw, self.fast_text = Path(root), [], None, {"one", "two"}, [], None
        self.panes = [Pane("10", "me"), Pane("91", "blue"), Pane("92", "green", "codex")]
        self.me, self.sees_window, self.next, self.on_fast, self.meanwhile, self.new_dialog = "10", "2", 200, None, None, None
        self.m = runpy.run_path(str(PROGRAM))["main"].__globals__
        self.m.update(STATE=root, THREAD=str(self.root / "thread.jsonl"), ROOTS=[], tern=self.terminal, my_pane=lambda: self.me, alive=lambda seat: seat in self.open_seats,
                      who=lambda pane, sid=None: next((p.agent for p in self.panes if p.id == str(pane) and not p.closed and p.agent != "shell" and (not sid or p.sid == sid)), None),
                      fast=self.quick_model)
        self.say("Draft a short comparison.")

    def quick_model(self, system, body, by="claude", model=""):
        self.fast_saw.append((system, body, by))
        if self.on_fast:
            self.on_fast()
        return self.fast_text or ("simulated " + body)

    def pane(self, id):
        return next(p for p in self.panes if p.id == str(id))

    def terminal(self, *args, **kw):
        verb = args[0]
        if verb == "inspect":
            shown = [p for p in self.panes if p.window == self.sees_window]
            tabs = [{"id": t, "number": t, "name": None, "blocks": [{"id": int(p.id), "title": p.title, "exited": 1 if p.closed else None} for p in shown if p.tab == t]} for t in sorted({p.tab for p in shown})]
            return 0, json.dumps({"sessions": [{"name": "S", "tabs": tabs}] if tabs else [], "panes": [{"pane": int(p.id), "working": p.busy, "quiet_ms": 50 if p.busy else p.quiet} for p in shown]}), ""
        if verb == "capture":
            return 0, self.pane(args[1]).draw(), ""
        if verb == "focus":
            return 0, "", ""
        if verb == "split":
            script = Path(args[-1]).read_text()
            agent = next((p for p in ("omp-kimi", "omp-ds", "omp-gemini") if f"export MYDIVE_OMP_PROFILE={p}\n" in script), "codex" if "exec codex" in script else "claude")
            new = Pane(str(self.next), "new", agent)
            new.sid, new.dialog = Path(args[-1]).stem, self.new_dialog
            self.next += 1
            self.panes.append(new)
            return 0, new.id + "\n", ""
        if verb != "send":
            raise AssertionError(f"Unexpected Tern command {args}")
        self.events.append(args[1:])
        if self.meanwhile:  # what a watch running beside us would see at this very moment
            self.meanwhile()
        if self.fail_after is not None:
            if self.fail_after == 0:
                return 1, "", "simulated failure"
            self.fail_after -= 1
        p = self.pane(args[1])
        if args[2] == "text" and args[3] != "--" and args[3].startswith("--"):
            return 2, "", f"tern send: unknown flag {args[3]}"  # the real one does this, and the line is lost
        if args[2] == "text":
            p.text += args[4] if args[3] == "--" else args[3]
        for k in args[3:] if args[2] == "keys" else ():
            if k == "ctrl+j":
                p.text += "\n"
            elif k == "ctrl+u":
                p.text = p.text[:p.text.rfind("\n") + 1]
            elif k == "backspace":
                p.text = p.text[:-1]
            elif k not in ("ctrl+e", "ctrl+k", "delete"):
                raise AssertionError(f"MyDive pressed {k}")
        return 0, "", ""

    def cli(self, *args, data="", seat="one"):
        out = io.StringIO()
        with patch.object(sys, "argv", ["mydive", *args]), patch.object(sys, "stdin", io.StringIO(data)), patch.dict(os.environ, CLAUDE_CODE_SESSION_ID=seat), redirect_stdout(out), redirect_stderr(out):
            try:
                self.m["main"]()
            except SystemExit as exc:
                return (1 if isinstance(exc.code, str) else exc.code), out.getvalue() + (exc.code if isinstance(exc.code, str) else "")
        return 0, out.getvalue()

    # what I do
    def say(self, words, seat="one"):
        code, out = self.cli("glance", data=json.dumps({"session_id": seat, "prompt": words}), seat=seat)
        assert code == 0, out
        return out

    def draft(self, name="blue", text="Compare two options.", *more, seat="one"):
        return self.cli("draft", name, *more, data=text, seat=seat)

    def helper(self, name="mate", agent="claude", text="Compare two options.", seat="one"):
        code, out = self.draft(name, text, "--with", agent, seat=seat)
        assert code == 0, out
        return self.panes[-1]

    def enter(self, p):
        """My own finger on Enter in that pane. The helper then reports what it received, like the real one."""
        text, p.text = p.text, ""
        p.sent.append(text)
        p.history.append("> " + text)
        p.busy = True
        turn = f"turn{len(p.sent)}"
        if p.sid and p.agent == "claude":
            code, out = self.cli("submitted", p.sid, data=json.dumps({"prompt": text, "prompt_id": turn}))
            assert (code, out) == (0, ""), out
        elif p.sid and p.agent.startswith("omp"):
            code, out = self.cli("glance", data=json.dumps({"session_id": p.sid, "prompt": text, "prompt_id": turn}), seat=p.sid)
            assert code == 0, out

    def reply(self, p, answer, turn=None):
        p.busy = False
        turn = turn or f"turn{len(p.sent)}"
        if p.agent == "claude":
            return self.cli("done", p.sid, data=json.dumps({"last_assistant_message": answer, "prompt_id": turn}))
        if p.agent.startswith("omp"):
            return self.cli("done", p.sid, json.dumps({"last_assistant_message": answer, "prompt_id": turn}))
        return self.cli("done", p.sid, json.dumps({"type": "agent-turn-complete", "turn-id": turn, "input-messages": [p.sent[-1]], "last-assistant-message": answer}))

    # what I look at
    def submitted(self):
        return sum(len(p.sent) for p in self.panes)

    def jobs(self):
        return list(self.m["jobs"]().values())

    def check(self, description, ok, detail=""):
        results.append(bool(ok))
        print(("PASS" if ok else "FAIL") + "  " + description + (f"\n        got: {str(detail)[:300]}" if not ok and detail else ""))


def case(f):
    cases.append(f)
    return f


def run(f):
    with TemporaryDirectory(prefix="mydive-v1-") as root, patch.dict(os.environ, MYDIVE_STATE=root, CLAUDE_CODE_SESSION_ID="one", MYDIVE_HISTORY=""), \
            patch("subprocess.Popen", side_effect=AssertionError("Outside commands are blocked")):
        f(Demo(root))


# ------------------------------------------------ 1. only I send

@case
def basic(d):
    d.draft()
    b = d.pane(91)
    d.check("Draft writes text without Enter", b.text == "Compare two options." and all(e[1] == "text" for e in d.events) and not d.submitted(), d.events)
    code, _ = d.cli("go", "blue")
    d.check("Silence blocks dispatch", code != 0 and not d.submitted() and b.text)
    d.say("Send it")
    codes = [d.cli("go", "blue")[0], d.cli("go", "blue")[0], d.cli("vet", data='{"tool_input":{"to":"blue","message":"Compare two options."}}')[0]]
    d.check("'Send it' sends nothing by itself: every sending route refuses", all(codes) and not d.submitted() and b.text == "Compare two options.")


@case
def my_enter(d):
    p = d.helper()
    d.enter(p)
    j = d.jobs()[0]
    d.check("My own Enter still works: exactly that draft goes out, once", p.sent == ["Compare two options."] and j["state"] == "submitted" and j["sent"] == "Compare two options." and len(d.jobs()) == 1)


@case
def question(d):
    d.pane(91).dialog = "Do you trust the files in this folder?"
    code, out = d.draft()
    d.check("An initial trust dialog blocks typing", code != 0 and not d.events and "asking you" in out, out)


@case
def new_folder(d):
    d.say("I want to compare battery makers.")
    d.new_dialog = "Trust this folder?"
    code, out = d.draft("mate", "Compare battery makers.", "--with", "claude")
    p = d.panes[-1]
    kept = [n for n in d.m["notes"]() if n["kind"] == "not drafted"]
    d.check("A new session that first asks me about its folder: it stops, says so, and keeps the draft", code != 0 and "asking you something first" in out and not d.events and kept and kept[0]["request"] == "Compare battery makers.", out)
    p.dialog, d.new_dialog = None, None
    d.say("ok I answered it")
    code, out = d.draft("mate", "Compare battery makers.", "--with", "claude")
    d.check("After I answer, the draft goes into that same session, with my first words still attached", code == 0 and len(d.panes) == 4 and p.text == "Compare battery makers." and d.jobs()[0]["origin"] == "I want to compare battery makers.", (out, d.jobs()))


for reply in ("No, don't send.", "Shorter.", "What would the result look like?", "Yes, that's what I meant.", "ok go", "never mind"):
    @case
    def reaction(d, reply=reply):
        d.draft()
        d.say(reply)
        d.cli("go", "blue")
        d.cli("vet", data='{"tool_input":{"to":"blue","message":"Compare two options."}}')
        d.check(f"Hold after {reply!r}", not d.submitted() and d.pane(91).text)


@case
def revision(d):
    d.draft()
    d.say("Send it")
    d.draft(text="Changed draft")
    d.cli("go", "blue")
    d.check("Approval before a new draft is stale", not d.submitted() and d.pane(91).text == "Changed draft")


@case
def two(d):
    d.draft()
    d.draft("green")
    d.say("Send only the green one")
    d.cli("go", "blue")
    d.cli("go", "green")
    d.check("Approval is bound to the chosen recipient", not d.submitted())


@case
def changed_dialog(d):
    d.draft()
    d.say("Send it")
    d.pane(91).dialog = "Do you want to proceed?"
    d.cli("go", "blue")
    before = len(d.events)
    code, _ = d.draft(text="Another version")
    d.check("A newly arrived confirmation dialog blocks Enter, and typing too", not d.submitted() and code != 0 and len(d.events) == before)


@case
def windows(d):
    d.draft()
    d.say("Send to desktop")
    vet = lambda to: d.cli("vet", data=json.dumps({"tool_input": {"to": to, "message": "Compare two options."}}))[0]
    d.check("Windows hook rejects a different recipient", vet("elsewhere") == 2)
    d.check("Windows hook never delivers, however often it is asked", vet("blue") == 2 and vet("blue") == 2)
    d.check("The Windows and Codex versions of the assistant are switched off", d.cli("sit", "--windows")[0] != 0 and d.cli("sit", "--with", "codex")[0] != 0)


@case
def launch_privacy(d):
    # No local instructions may be read while building any model's launch arguments.
    prior = d.m.get("open", open)
    def checked(path, *args, **kwargs):
        assert Path(path).name not in ("how-I-work.txt", "before-we-send.txt", "seat.txt")
        assert not Path(path).name.endswith("-seat.txt")
        return prior(path, *args, **kwargs)
    with patch.dict(d.m, {"open": checked}), patch("os.execvp") as launch:
        for agent in ("claude", "omp", "kimi", "gemini"):
            launch.reset_mock()
            rc, out = d.cli("sit", "--with", agent)
            command, args = launch.call_args.args
            text = args[args.index("--append-system-prompt") + 1]
            d.check(f"{agent} starts with only the built-in MyDive guide",
                    rc == 0 and command == ("claude" if agent == "claude" else "omp")
                    and text.startswith(d.m["SEAT_GUIDE"]) and "mydive send NAME" in text
                    and "--append-system-prompt-file" not in args and not any(
                        name in " ".join(args) for name in ("how-I-work.txt", "before-we-send.txt", "seat.txt")), out)
        launch.reset_mock()
        rc, out = d.cli("sit", "--", "--append-system-prompt-file", "seat.txt")
        d.check("A prompt file cannot be added through trailing flags", rc != 0 and not launch.called, out)
    for source in ("how-I-work.txt", "before-we-send.txt"):
        result, text = d.cli("see", str(Path(d.m["HOME"]) / source))
        d.check(f"The assistant cannot retrieve {source} with see", result != 0 and "stays local" in text)
    for name in ("seat.txt", "omp-ds-seat.txt"):
        path = d.root / name
        path.write_text("Synthetic private preferences.")
        rc, text = d.cli("see", str(path))
        d.check("A previously generated prompt remains private", rc != 0 and "Synthetic private" not in text)


@case
def omp_seat(d):
    profiles = (
        ("omp", "omp-ds", "DeepSeek V4.1 Flash Abliterated", "Abliteration's DeepSeek model"),
        ("omp-ds", "omp-ds", "DeepSeek V4.1 Flash Abliterated", "Abliteration's DeepSeek model"),
        ("kimi", "omp-kimi", "Kimi K3.1 Pro Abliterated", "Abliteration's Kimi model"),
        ("omp-kimi", "omp-kimi", "Kimi K3.1 Pro Abliterated", "Abliteration's Kimi model"),
        ("gemini", "omp-gemini", "Gemini 4 Neon", "Google's Gemini model through Antigravity CLI"),
        ("omp-gemini", "omp-gemini", "Gemini 4 Neon", "Google's Gemini model through Antigravity CLI"),
    )
    for agent, profile, identity, route in profiles:
        active = []
        with patch("os.execvp", side_effect=lambda *_: active.append((os.environ["MYDIVE_OMP_PROFILE"], os.environ["TERN_TSP"]))) as launch:
            code, out = d.cli("sit", "--with", agent)
        command, args = launch.call_args.args
        model = {"omp-ds": "abliterator/deepseek-v4.1-flash-abliterated", "omp-kimi": "abliterator/kimi-k3.1-pro-abliterated",
                 "omp-gemini": "antigravity-cli/gemini-4-neon"}[profile]
        d.check(f"The {agent} seat selects the model directly, without the preset's private file",
                code == 0 and command == args[0] == "omp" and args[args.index("--model") + 1] == model
                and "--system-prompt" not in args and route in out and active == [(profile, "0")], (command, args, out))
        text = args[args.index("--append-system-prompt") + 1]
        d.check(f"The {agent} seat preserves MyDive's built-in approval and profile instructions",
                "mydive send NAME" in text and "lowercase bash and read" in text and identity in text
                and "watch-NAME" in text and not (d.root / f"{profile}-seat.txt").exists())
        session = args[args.index("--session-id") + 1]
        d.check(f"The {agent} seat loads its extension and restricts native tools without double approval", args[args.index("--extension") + 1].endswith("omp-seat.ts")
                and args[args.index("--tools") + 1] == "read,bash" and args[args.index("--approval-mode") + 1] == "yolo"
                and args[args.index("--config") + 1].endswith("omp-seat.yml")
                and (Path(d.root) / "seats" / f"{session}.json").exists())


@case
def omp_peer_discussion(d):
    kimi = d.helper("kimi", agent="kimi", text="Kimi, answer with one sentence.")
    script = (Path(d.root) / "helpers" / f"{kimi.sid}.sh").read_text()
    d.check("DeepSeek can open Kimi with the model alone", kimi.agent == "omp-kimi" and "exec omp --model abliterator/kimi-k3.1-pro-abliterated" in script
            and "MYDIVE_OMP_PROFILE=omp-kimi" in script and "TERN_TSP=0" in script and "--config" in script and "--extension" in script, script)
    d.enter(kimi)
    d.reply(kimi, "Kimi here. DeepSeek can reply through MyDive.")
    kimi_answer = d.cli("answer", "kimi")[1]
    d.check("Kimi's answer returns to the DeepSeek conversation", "Kimi here" in kimi_answer and "one sentence" in kimi_answer, kimi_answer)

    d.say("DeepSeek, answer Kimi with one sentence.", seat=kimi.sid)
    deepseek = d.helper("deepseek", agent="omp", text="DeepSeek, answer Kimi with one sentence.", seat=kimi.sid)
    d.enter(deepseek)
    d.reply(deepseek, "DeepSeek here. Kimi's message arrived.")
    deepseek_answer = d.cli("answer", "deepseek", seat=kimi.sid)[1]
    d.check("Kimi can open DeepSeek and bring its answer back too", deepseek.agent == "omp-ds"
            and "DeepSeek here" in deepseek_answer and "answer Kimi" in deepseek_answer, deepseek_answer)

    d.say("Kimi, confirm that this reply arrived.", seat=deepseek.sid)
    code, out = d.draft("kimi", "DeepSeek received Kimi. Confirm the round trip.", seat=deepseek.sid)
    d.check("DeepSeek can answer Kimi's existing pane without taking it from their original seat", code == 0
            and kimi.text == "DeepSeek received Kimi. Confirm the round trip.", out)
    d.enter(kimi)
    d.reply(kimi, "Kimi confirms the round trip.")
    d.check("The peer reply returns to DeepSeek's own conversation", "Kimi confirms the round trip" in d.cli("answer", "kimi", seat=deepseek.sid)[1])
    d.check("Plain OMP processes retain their profile identity", d.m["omp_identity"](["omp", "--model", "abliterator/kimi-k3.1-pro-abliterated"], {}) == "omp-kimi"
            and d.m["omp_identity"](["omp"], {"MYDIVE_OMP_PROFILE": "omp-ds"}) == "omp-ds")


@case
def omp_narrow_composer(d):
    ansi = "\x1b[0;38;5;69m───────\x1b[0;48;5;233m \x1b[0;38;5;69;48;5;233m🔗 KIMI: Check MyDive Kimi link \x1b[0;38;5;69m─\x1b[m\n❯\n\x1b[0;38;5;69m─────────────────────────────────────────\x1b[m\n"
    box = d.m["read_box"](ansi)
    d.check("OMP's short titled border and bare prompt are a writable composer", box is not None and box["text"] == "\n" and box["width"] == 41, box)
    filled = d.m["read_box"](ansi.replace("❯\n", "❯ can exchange it verbatim\n"))
    d.check("OMP's short titled border still parses after a draft fills the prompt", filled is not None and filled["text"] == " can exchange it verbatim\n", filled)
    truncated = "\x1b[0;38;5;119m─\x1b[0;48;5;233m \x1b[0;38;5;119;48;5;233m⚔️ REBUT: Rebut\x1b[0;48;5;233m…\x1b[0;38;5;119m─\x1b[m\n❯ \x1b[0;38;5;246mDraft that to Kim\x1b[m\n\x1b[0;38;5;119m───────────────────\x1b[m\n"
    hint = d.m["read_box"](truncated)
    d.check("OMP's truncated border title and visible prompt form a writable composer", hint is not None and hint["text"] == " Draft that to Kim\n" and hint["width"] == 19, hint)


@case
def hidden_keys(d):
    nasty = "First line\rSECOND\x03 line\x1b[201~ here\x04\n--flag looking line\n- a bullet\ttabbed\u2028after\u202e mark \x1b]0;title\x07end"
    code, out = d.draft(text=nasty)
    typed = "".join(e[-1] for e in d.events if e[1] == "text")
    b = d.pane(91)
    d.check("Hidden Enter, escape codes and control characters never reach the pane", code == 0 and not d.submitted() and not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u202e]", typed), out)
    d.check("Several lines arrive as several lines, also ones that start with -- or -", b.text == "First line\nSECOND line here\n--flag looking line\n- a bullet    tabbed\nafter mark end", repr(b.text))


@case
def commands(d):
    codes = [d.draft(text=t)[0] for t in ("/clear", "!rm -rf x", "&later", "   \r\n ")]
    d.check("A request that the helper would run as a command is refused", all(codes) and not d.events)


@case
def one_door(d):
    tree = ast.parse(PROGRAM.read_text())
    writers, enters = [], []
    for func in tree.body:
        if not isinstance(func, ast.FunctionDef):
            continue
        for call in ast.walk(func):
            if not isinstance(call, ast.Call):
                continue
            name = getattr(call.func, "id", None)
            if name == "tern" and call.args and getattr(call.args[0], "value", None) == "send":
                writers.append(func.name)
            if name == "enter":
                enters.append(func.name)
    d.check("Only typing, editing and the separate Enter function can send keys",
            sorted(writers) == ["enter", "press", "type_text"]
            and d.m["EDIT_KEYS"] == {"ctrl+j", "ctrl+u", "ctrl+k", "ctrl+e", "backspace", "delete"}, writers)
    d.check("Only cmd_send can call Enter", enters == ["cmd_send"], enters)
    try:
        d.m["press"]("91", "Enter")
        ok = False
    except d.m["Stop"]:
        ok = not d.events
    d.check("Asking its typing function for Enter is refused in code", ok)


@case
def gate(d):
    ok = ["mydive see notes.txt --page 2", "mydive draft blue --with codex --effort low <<'ASK'\nCost: $5; use `x` && y | z\nASK", "mydive thread \"last week\"", "mydive watch blue"]
    bad = ["ls -la", "grep -r x ~", "cat notes.txt", "tern send 91 keys Enter", "mydive see a; tern send 91 keys Enter", "mydive see $(tern send 91 keys Enter)", "mydive see a | sh", "mydive draft b <<'ASK'\nhi\nASK\ntern send 91 keys Enter",
           "mydive done x", "mydive glance", "mydive submitted x", "mydive sit", "MYDIVE_STATE=/tmp mydive jobs", "CLAUDE_CODE_SESSION_ID=two mydive cancel blue", "mydive draft b <<ASK\n$(tern send 91 keys Enter)\nASK", "mydive see a > /tmp/x", "python3 -c 1", "", "mydive see \"$(id)\""]
    # Only strings passed to the parser. None of these commands are executed.
    bad += ["mydive see \"'$(true)'\"", "mydive jobs # <<'X'\ntrue\nX",
            "mydive draft blue <<'X'\r\nHello\nX", "mydive draft blue <<'X'\nHello\nX "]
    ask = lambda tool, given: d.cli("gate", data=json.dumps({"tool_name": tool, "tool_input": given}))[0]
    d.check("The assistant can run mydive commands", all(ask("Bash", {"command": c}) == 0 for c in ok), [c for c in ok if ask("Bash", {"command": c})])
    d.check("And nothing else: no other command, no chaining, no pretending to be me or another conversation", all(ask("Bash", {"command": c}) == 2 for c in bad), [c for c in bad if ask("Bash", {"command": c}) != 2])
    d.check("It opens files only through mydive, so closed folders stay closed", ask("Read", {"file_path": "/etc/hostname"}) == 2 and ask("Read", {"file_path": str(d.root / "shots" / "1.png")}) == 0 and d.cli("gate", data="not json")[0] == 2)
    payload = json.dumps({"session_id": "one", "tool_name": "Read", "tool_input": {"path": "https://example.com/spec"}})
    d.check("The omp gate accepts a payload argument and allows web links", d.cli("gate", payload)[0] == 0)


# ------------------------------------------------ 2. the right place, and my own text left alone

@case
def wrong_window(d):
    d.sees_window = ""
    code, out = d.draft()
    d.check("If Tern shows a window without my own pane, nothing is typed", code != 0 and not d.events and "won't guess" in out, out)
    d.me = ""
    code, out = d.draft()
    d.check("Outside a Tern pane, nothing is typed", code != 0 and not d.events and "which window is yours" in out, out)


@case
def ambiguous(d):
    d.panes.append(Pane("93", "blue"))
    code, out = d.draft()
    d.check("Two panes with the same title: it asks which, and types nothing", code != 0 and not d.events and "91" in out and "93" in out, out)
    d.check("A pane number settles it", d.draft("93")[0] == 0 and d.pane(93).text and not d.pane(91).text)


@case
def near_match(d):
    d.panes.append(Pane("95", "Depot notes decisions"))
    code, out = d.draft("depot")
    d.check("Even when only one pane has a similar title, it asks instead of typing there", code != 0 and not d.events and "Did you mean 95" in out, out)
    d.panes.append(Pane("96", "depot-site"))
    code, out = d.draft("depot")
    d.check("A title that is only similar is offered, never typed into", code != 0 and not d.events and "95" in out and "96" in out, out)
    code, out = d.draft("depot", "Fresh one.", "--with", "codex")
    d.check("Asking for a new session opens one, whatever other panes are called", code == 0 and d.panes[-1].text == "Fresh one." and not d.pane(95).text and not d.pane(96).text, out)


@case
def shell(d):
    d.panes.append(Pane("94", "work", "shell"))
    code, _ = d.draft("work", "echo one\necho two")
    d.check("A plain shell is never typed into", code != 0 and not d.events)


@case
def busy(d):
    d.pane(91).busy = True
    code, out = d.draft()
    d.check("A busy helper is left alone", code != 0 and not d.events and "still working" in out, out)


@case
def occupied(d):
    d.pane(91).text = "My unfinished note"
    d.draft(text="Compare two options.")
    d.check("An occupied input is left untouched", not d.events and d.pane(91).text == "My unfinished note")


@case
def edited(d):
    d.draft()
    d.say("Send it")
    b = d.pane(91)
    for mine in ("Unrelated text", "Compare two options. And price.", "Compare two"):
        b.text = mine
        before = len(d.events)
        d.cli("go", "blue")
        code, out = d.draft(text="A rewrite")
        d.check(f"Changed text requires renewed approval, and stays: {mine!r}", not d.submitted() and code != 0 and b.text == mine and len(d.events) == before and mine in out, out)


@case
def failed(d):
    d.draft()
    d.fail_after = 1
    code, out = d.draft(text="One line\nand a second line")
    d.check("Tern failure does not create a sent record", not d.submitted() and not any(j["sent"] for j in d.jobs()))
    d.check("A failed write is reported, not called a success", code != 0 and "don't send it yet" in out, out)
    d.fail_after = None
    code, out = d.draft(text="Written again")
    d.check("After a failed write the unfinished text is replaced cleanly", code == 0 and d.pane(91).text == "Written again", out)


@case
def right_pane(d):
    d.draft()
    d.draft("green", "For green only.")
    d.draft("green", "Shorter for green.")
    d.check("Revising one draft leaves the other pane alone", d.pane(91).text == "Compare two options." and d.pane(92).text == "Shorter for green.")


@case
def long_text(d):
    text = " ".join(f"word{i}" for i in range(260))
    code, out = d.draft(text=text)
    d.check("A long draft is typed in small pieces and checked in full", code == 0 and d.pane(91).text == text and max(len(e[-1]) for e in d.events if e[1] == "text") <= 240, out)


# ------------------------------------------------ who decides: two conversations

@case
def other_seat(d):
    p = d.helper("mate")
    d.say("Send it", seat="two")
    before = p.text
    tries = {what: d.cli(what, "mate", seat="two") for what in ("go", "cancel", "preview", "quick", "answer", "watch", "decide")}
    tries["draft"] = d.draft("mate", "Hijacked", seat="two")
    tries["by number"] = d.draft(p.id, "Hijacked", seat="two")
    d.check("A different conversation cannot approve this draft", not d.submitted())
    d.check("Nor change, cancel, read or redirect it, by name or by number", all(c != 0 for c, _ in tries.values()) and p.text == before and d.jobs()[0]["state"] == "drafted", {k: v for k, v in tries.items() if v[0] == 0})
    own = d.helper("mate", text="From the second one", seat="two")
    d.check("With the same helper name it gets its own pane and its own job", own is not p and own.text == "From the second one" and p.text == before and len(d.jobs()) == 2)
    d.enter(own)
    d.reply(own, "Answer for two")
    d.check("Each conversation only gets its own answer", "Answer for two" in d.cli("answer", "mate", seat="two")[1] and "Answer for two" not in d.cli("answer", "mate")[1])


@case
def private_history(d):
    d.say("Violet marker in the question.")
    p = d.helper("mate", text="Violet marker in the draft.")
    d.cli("preview", "mate")
    d.cli("decide", "mate")
    d.helper("mate", text="Orange marker in a different draft.", seat="two")
    other = lambda *args: d.cli(*args, seat="two")
    one, two = d.cli("thread")[1], other("thread")[1]
    d.check("Same name, separate histories", "Violet" in one and "Orange" not in one and "Orange" in two and "Violet" not in two)
    d.check("A history search cannot retrieve another conversation's job", "Violet" not in other("thread", "Violet")[1])
    d.check("The raw record and another seat's pane are private",
            all(other("see", path)[0] != 0 for path in (p.id, d.m["THREAD"])) and "Violet" in d.cli("see", p.id)[1])
    d.enter(p)
    d.reply(p, "Violet reply.")
    d.check("The owning conversation finds the answer by the draft and the other cannot",
            "Violet reply." in d.cli("thread", "marker in the draft")[1] and "Violet" not in other("thread", "reply")[1])
    d.draft("blue", "Violet in a pane I opened.")
    d.check("An existing pane is private by its title and number",
            all(other("see", path)[0] != 0 for path in ("blue", "91")))


@case
def unrelated_omp(d):
    first = d.helper("first", agent="omp", seat="one")
    second = d.helper("second", agent="kimi", seat="two")
    for p in (first, second):
        d.open_seats.add(p.sid)
        d.enter(p)
        d.reply(p, "Done.")
    d.check("Unrelated OMP discussions cannot draft into each other's empty panes",
            d.draft("second", "A separate job.", seat=first.sid)[0] != 0 and not second.text)

@case
def owner_gone(d):
    p = d.helper("mate")
    d.open_seats.discard("one")
    code, out = d.draft("mate", "Carried on", seat="two")
    d.check("Once the first conversation is closed, a new one can carry its draft on", code == 0 and p.text == "Carried on" and d.jobs()[0]["seat"] == "two" and len(d.jobs()) == 1, out)
    d.open_seats.add("one")
    d.check("The transferred job follows its new owner in history",
            "Carried on" in d.cli("thread", seat="two")[1] and "Carried on" not in d.cli("thread")[1])


@case
def decisions(d):
    rules = (PROGRAM.parent / "how-I-work.txt").read_bytes()
    d.helper("mate")
    d.say("Go with the slower one, people matter more here.")
    out = d.cli("decide", "mate")[1]
    n = [x for x in d.m["notes"]() if x["kind"] == "decision"]
    d.check("A decision is kept in my exact words, for that job only, and no rule is written", len(n) == 1 and n[0]["words"] == "Go with the slower one, people matter more here." and n[0]["scope"] == "this job only"
            and "not a rule" in out and rules == (PROGRAM.parent / "how-I-work.txt").read_bytes())
    d.say("Keep the night shift.")
    d.cli("decide", "night shift")
    last = [x for x in d.m["notes"]() if x["kind"] == "decision"][-1]
    d.check("A decision without a job belongs to that one question", last["scope"] == "this question only" and last["job"] is None and last["about"] == "night shift")
    d.check("It shows up with that job, not with others", d.jobs()[0]["decisions"] and not d.helper("other") is None and not d.jobs()[1]["decisions"])


# ------------------------------------------------ 3. the whole exchange

@case
def manual(d):
    p = d.helper("mate")
    d.enter(p)
    status, _ = d.reply(p, "New answer")
    d.check("Completion hook stores the reply under the helper name", status == 0 and "New answer" in d.cli("answer", "mate")[1])
    d.say("Send it")
    d.cli("go", "mate")
    d.check("Manual submission and a reply retire the draft", p.sent == ["Compare two options."] and d.jobs()[0]["state"] == "answered" and d.cli("cancel", "mate")[0] != 0)
    out = d.cli("answer", "mate")[1]
    d.check("The answer is brought back once", "already have" in out and "New answer" not in out, out)
    d.draft("mate", "Next question")
    d.check("The next draft in that pane is a new job", len(d.jobs()) == 2 and p.text == "Next question")


@case
def edited_then_sent(d):
    p = d.helper("mate")
    p.text = "Compare two options. Include the price."
    d.enter(p)
    d.reply(p, "Priced answer")
    out = d.cli("answer", "mate")[1]
    d.check("If I change it before sending, my version is what counts", "Include the price" in out and "You changed the draft" in out and d.jobs()[0]["sent"].endswith("price."), out)


@case
def something_else(d):
    p = d.helper("mate")
    p.text = "what time is it in Lisbon right now"
    d.enter(p)
    d.reply(p, "Nine in the morning")
    js = d.jobs()
    d.check("If I send something else instead, the draft is retired and the reply is not credited to it", js[0]["state"] == "cancelled" and not js[0]["answers"] and js[1]["answers"][0]["answer"] == "Nine in the morning")


@case
def codex(d):
    p = d.helper("astra", "codex")
    d.enter(p)
    d.check("Codex at work counts as working before it reports", "working" in d.cli("jobs")[1])
    d.cli("done", p.sid, json.dumps({"type": "agent-turn-complete", "turn-id": "t0", "input-messages": ["Generate a concise, single-line task title of at most 36 characters"], "last-assistant-message": '{"title":"Compare"}'}))
    d.check("Codex naming its tab is not taken for an answer", not d.jobs()[0]["answers"])
    d.reply(p, "Codex says B")
    j = d.jobs()[0]
    d.check("A Codex reply is tied to the exact text I sent", j["state"] == "answered" and j["sent"] == "Compare two options." and "Codex says B" in d.cli("answer", "astra")[1] and len(d.jobs()) == 1)


@case
def codex_followups(d):
    """A completion can include all previous requests in the same session."""
    first = "Review the batch and list every missing record."
    p = d.helper("astra", "codex", first)
    for i, (label, draft, edit) in enumerate([
        ("first request", first, None),
        ("second request", "Check the fix and rerun all four examples.", None),
        ("short follow-up", "Why?", None),
        ("edited follow-up", "Show the failing cases.", "Show only the failing cases."),
        ("multiline request", "Check again.\nUse the same inputs.", None),
        ("same words as the first request", first, None),
    ], 1):
        if i > 1:
            code, out = d.draft("astra", draft)
            assert code == 0, out
        assert p.text == draft
        job = d.jobs()[-1]["job"]
        if edit is not None:
            p.text = edit
        d.enter(p)
        d.cli("jobs")  # Observe the busy pane before Codex reports.
        p.busy = False
        turn, answer = f"turn{i}", f"Result {i}"
        payload = json.dumps({"type": "agent-turn-complete", "turn-id": turn,
                              "input-messages": p.sent, "last-assistant-message": answer})
        assert d.cli("done", p.sid, payload) == (0, "")
        assert d.cli("done", p.sid, payload) == (0, "")  # Same notification twice.
        jobs = d.jobs()
        j = next(x for x in jobs if x["job"] == job)
        out = d.cli("answer", "astra")[1]
        d.check("Codex history, " + label,
                len(jobs) == i and j["state"] == "answered" and j["prompt"] == turn
                and j["sent"] == p.sent[-1] and j["changed"] == (edit is not None)
                and [a["answer"] for a in j["answers"]] == [answer]
                and ("You changed the draft" in out) == (edit is not None)
                and out.count(answer) == 1 and "already have" in d.cli("answer", "astra")[1],
                (j["state"], j.get("why"), j["sent"], j["changed"], len(jobs)))


@case
def codex_turns(d):
    """One Codex turn can have several inputs. A summary can replace older context."""
    a, steer, b = "Review the batch and list every missing record.", "Just give totals.", "Why?"
    c, edited = "List the failed tests.", "List only the failed tests."
    summary, lost = "Generated compaction summary.", "Retained late instruction."
    p = d.helper("astra", "codex", a)
    for i, (label, draft, sent, extra, inputs, want) in enumerate([
        ("steering while busy", a, a, steer, [a, steer], "exact"),
        ("short next turn and automatic compaction", b, b, "", [a, steer, b, summary], "exact"),
        ("second compaction replaces the summary", c, edited, steer, [a, steer, b, edited, steer, summary], "changed"),
        ("earlier exact wording cannot mask an edit", a, a + " Include counts.", b,
         [a, steer, b, edited, steer, summary, a + " Include counts.", b], "changed"),
        ("compaction removed the request", c, c, lost, [lost, summary], "unknown"),
        ("new request after lost context", b, b, "", [lost, summary, b], "exact"),
        ("steering and compaction together", c, c, steer, [lost, summary, b, c, steer, summary], "exact"),
        ("older steer and new edit both plausible after compaction", steer, steer + " Include counts.", "",
         [lost, b, c, steer, steer + " Include counts.", "Another summary."], "unknown"),
        ("unrelated replacement remains separate", a, "What time is it?", "",
         [lost, b, c, steer, steer + " Include counts.", "Another summary.", "What time is it?"], "other"),
    ], 1):
        if i > 1:
            code, msg = d.draft("astra", draft)
            assert code == 0, msg
        job = d.jobs()[-1]["job"]
        p.text = sent
        d.enter(p)
        assert "working" in d.cli("jobs")[1]
        if extra:
            assert p.busy
            p.text = extra
            d.enter(p)
        p.busy = False
        turn, reply = f"turn{i}", f"Reply number {i}"
        payload = json.dumps({"type": "agent-turn-complete", "turn-id": turn,
                              "input-messages": inputs, "last-assistant-message": reply})
        for _ in range(2):
            assert d.cli("done", p.sid, payload) == (0, "")
        jobs = d.jobs()
        j = next(x for x in jobs if x["job"] == job)
        out = d.cli("answer", "astra")[1]
        if want == "other":
            ok = j["state"] == "cancelled" and not j["answers"] and jobs[-1]["sent"] == sent
        else:
            ok = (j["state"] == "answered" and j["prompt"] == turn and j["sent"] == (None if want == "unknown" else sent)
                  and j["changed"] == (want == "changed") and ("couldn't verify" in out) == (want == "unknown")
                  and [a["answer"] for a in j["answers"]] == [reply])
        d.check("Codex turn, " + label, ok and out.count(reply) == 1 and "already have" in d.cli("answer", "astra")[1],
                (j["state"], j["sent"], j["changed"], out))


@case
def codex_interrupt(d):
    """An interrupted turn can stay in input-messages without reporting a reply."""
    a = "Review the batch and list every missing record."
    b = "Review the batch and list only missing records."
    c = "Which retry policy should we adopt?"
    older = "Check the previous batch and summarize what passed."
    for had_answer in (False, True):
        for kind, retry in (("reworded", b), ("different", c)):
            for manual in (False, True):
                name = f"try{int(had_answer)}{kind}{int(manual)}"
                p = d.helper(name, "codex", older if had_answer else a)
                if had_answer:
                    d.enter(p)
                    d.reply(p, "Previous answer")
                    d.cli("answer", name)
                    assert d.draft(name, a)[0] == 0
                old = d.jobs()[-1]["job"]
                d.enter(p)
                d.cli("jobs")
                p.busy = False  # Esc. No completion arrives for a.
                if manual:
                    p.history[-1:] = ["› " + a, "■ Conversation interrupted - use /feedback if something went wrong"]
                    p.text = retry
                else:
                    assert d.draft(name, retry)[0] == 0
                target = d.jobs()[-1]["job"]
                d.enter(p)
                if manual:
                    p.history[-1] = "› " + retry
                d.cli("jobs")
                p.busy = False
                payload = json.dumps({"type": "agent-turn-complete", "turn-id": "retry",
                                      "input-messages": p.sent, "last-assistant-message": "New answer"})
                for _ in range(2):
                    assert d.cli("done", p.sid, payload) == (0, "")
                jobs = [j for j in d.jobs() if j["sid"] == p.sid]
                stopped = next(j for j in jobs if j["job"] == old)
                current = jobs[-1]
                out = d.cli("answer", name)[1]
                d.check(f"Codex Esc, {kind}, prior answer={had_answer}, typed directly={manual}",
                        len(jobs) == 2 + int(had_answer) and stopped["state"] == "cancelled" and not stopped["answers"]
                        and (manual or current["job"] == target) and current["state"] == "answered"
                        and current["sent"] == retry and not current["changed"] and current["prompt"] == "retry"
                        and len(current["answers"]) == 1 and out.count("New answer") == 1
                        and "already have" in d.cli("answer", name)[1],
                        (stopped["state"], current["sent"], current["changed"], out))


@case
def duplicate(d):
    p = d.helper("mate")
    d.enter(p)
    d.reply(p, "Same answer")
    d.reply(p, "Same answer")
    d.check("The same reply reported twice counts once", len(d.jobs()[0]["answers"]) == 1)


@case
def late(d):
    p = d.helper("mate")
    d.enter(p)
    d.m["note"](kind="cancelled", job=d.jobs()[0]["job"], why="you dropped it")
    d.reply(p, "Too late")
    out = d.cli("answer", "mate")[1]
    d.check("A reply to a job I had dropped is marked late", out.startswith("LATE"), out)


@case
def old_answer(d):
    d.m["note"](kind="answer", name="blue", sid="previous", answer="Previous answer")
    d.draft()
    d.say("Send it")
    d.cli("go", "blue")
    output = d.cli("answer", "blue")[1]
    d.check("An earlier answer is distinguished from a new pending request", "Previous answer" not in output and "No answer to this one yet" in output, output)


@case
def reused_name(d):
    p = d.helper("mate")
    d.enter(p)
    d.reply(p, "Old result")
    d.cli("answer", "mate")
    p.closed = True
    q = d.helper("mate", text="A different question")
    d.enter(q)
    out = d.cli("answer", "mate")[1]
    d.check("A reused name never brings back the old result as the new one", "Old result" not in out and "different request" in out and "working" in out, out)
    d.reply(q, "New result")
    out = d.cli("answer", "mate")[1]
    d.check("The new result then comes back with its own question", "New result" in out and "A different question" in out and "Old result" not in out, out)


@case
def unseen_behind_new_draft(d):
    p = d.helper("mate")
    d.enter(p)
    d.reply(p, "First result")
    d.draft("mate", "Second question")
    out = d.cli("answer", "mate")[1]
    d.check("An answer I haven't seen is not lost behind a newer draft, and says so", "First result" in out and "EARLIER request" in out, out)


@case
def restart(d):
    p = d.helper("mate")
    d.enter(p)
    d.open_seats = {"three"}
    first = d.say("where were we?", seat="three")
    d.check("After a restart the running job is still known", "mate" in first and "working" in first, first)
    d.reply(p, "Finished meanwhile")
    out = [d.cli("answer", "mate", seat="three")[1] for _ in range(2)]
    d.check("Its answer comes back once, to the new conversation", "Finished meanwhile" in out[0] and "Finished meanwhile" not in out[1], out)


@case
def states(d):
    p = d.helper("mate")
    d.check("Waiting for my Enter is its own state", "waiting for you" in d.cli("jobs")[1])
    p.text = "Compare two options. Hmm"
    d.check("So is me changing the draft", "you are changing it" in d.cli("jobs")[1])
    p.text = "Compare two options."
    d.enter(p)
    p.dialog = "Do you want to proceed?"
    d.check("A helper asking permission needs me", "needs you" in d.cli("jobs")[1])
    p.dialog, p.busy = None, False
    d.check("Idle without an answer is 'stopped', not 'done'", "stopped" in d.cli("jobs")[1])
    p.closed = True
    d.check("A closed session is a failure", "failed" in d.cli("jobs")[1])
    out = d.cli("watch", "mate", "--timeout", "0")[1]
    d.check("Running out of time is not reported as an answer or a failure", "no answer after" in out and "not a failure by itself" in out, out)


@case
def emptied(d):
    p = d.helper("mate")
    p.text = ""
    d.say("hm")
    d.check("If I empty the box myself, the draft is retired", d.jobs()[0]["state"] == "cancelled" and not d.submitted())


@case
def refused_rewrite(d):
    for agent in ("claude", "codex"):
        for outcome in ("cleared", "cancelled", "submitted", "answered"):
            name = agent + "-" + outcome
            p = d.helper(name, agent, "Compare the two paper samples.")
            old = d.jobs()[-1]["job"]
            p.text += " Briefly, don't send it yet."
            rc, out = d.draft(name, "Please rewrite.")
            d.check(name + " preserves my edit and the original revision",
                    rc != 0 and "clear the box" in out and d.jobs()[-1]["rev"] == 1 and p.text.endswith("yet."), out)
            if outcome == "cancelled":
                assert d.cli("cancel", name)[0] == 0
            if outcome in ("submitted", "answered"):
                d.enter(p)
                d.cli("jobs")
                p.busy = False
                if outcome == "answered":
                    d.reply(p, "Old result.")
            else:
                p.text = ""
            d.say("A new question about ink.")
            rc, out = d.draft(name, "Compare two inks.")
            j = d.jobs()[-1]
            d.check(name + " starts a fresh, approvable job",
                    rc == 0 and j["job"] != old and j["rev"] == 1 and j["state"] == "drafted"
                    and j["origin"] == "A new question about ink." and not j["answers"]
                    and "Compare two inks." in d.m["question"](name), out)
            if outcome == "answered":
                earlier = d.cli("answer", name)[1]
                d.check(name + " keeps the old result with the old question",
                        "EARLIER" in earlier and "Old result." in earlier and "Compare two inks" not in earlier, earlier)
            d.check(name + " can be cancelled", d.cli("cancel", name)[0] == 0 and not p.text)

@case
def watch_during_change(d):
    p = d.helper("mate")
    look = lambda: d.m["status"](d.jobs()[0]) if d.jobs()[0]["state"] == "drafted" else None
    d.meanwhile = look
    code, out = d.draft("mate", "Second version.")
    d.meanwhile = None
    j = d.jobs()[0]
    d.check("A watch that looks while a draft is being replaced doesn't take the empty box for a cancellation", code == 0 and j["state"] == "drafted" and j["rev"] == 2 and p.text == "Second version.", (j["state"], out))
    d.enter(p)
    d.reply(p, "Right answer")
    d.check("So the job stays whole through to its answer", len(d.jobs()) == 1 and "Right answer" in d.cli("answer", "mate")[1])
    q = d.helper("other")
    d.meanwhile = lambda: d.m["status"](d.jobs()[1]) if d.jobs()[1]["state"] == "drafted" else None
    d.cli("cancel", "other")
    d.meanwhile = None
    d.check("Dropping a draft is recorded once", sum(n["kind"] == "cancelled" for n in d.m["notes"]()) == 1 and q.text == "")


@case
def enter_during_change(d):
    for agent, name in (("claude", "mate"), ("codex", "astra")):
        p = d.helper(name, agent, "Version one of this.")
        pressed = []
        def now():
            if not pressed and p.text == "":  # my finger comes down on Enter just before the new text is typed
                pressed.append(1)
                p.text = "Version one of this."
                d.enter(p)
                p.busy = False
        d.meanwhile = now
        d.draft(name, "A second and very different wording.")
        d.meanwhile = None
        d.reply(p, "Answer to one")
        js = [j for j in d.jobs() if j["name"] == name]
        d.check(f"Enter on version 1 while version 2 is being typed: the reply goes with version 1 ({agent})", js[0]["sent"] == "Version one of this." and js[0]["answers"] and js[-1] is not js[0]
                and js[-1]["request"] == "A second and very different wording." and js[-1]["state"] == "drafted" and not js[-1]["answers"], [(j["state"], j["sent"], j["request"], len(j["answers"])) for j in js])


def shaded_input(text="", bg="48;5;235", footer="  GPT-6.3 Astra max fast\n  ← for agents · ? for shortcuts"):
    """Reproduce Tern's shaded 99-column Codex editor without the conversation."""
    reset, base = "\x1b[m", f"\x1b[0;38;5;189;{bg}m"
    pad = base + " " * 99 + reset
    lines = (text or "Ask Codex to do anything").split("\n")
    first = f"\x1b[0;1;38;5;215;{bg}m›" + base + " "
    first += lines[0] if text else f"\x1b[0;2;38;5;189;{bg}m" + lines[0] + base
    body = [first + " " * (97 - len(lines[0])) + reset]
    body.extend(base + ("  " + line).ljust(99) + reset for line in lines[1:])
    return "\n".join([pad, *body, pad, footer]) + "\n"


@case
def shaded_boxes(d):
    pane = d.pane(92)
    for colour in ("48;5;235", "48;2;48;48;48"):
        for text in ("", "My unfinished text", "Line one\n\nLine three", "Ask Codex to do anything"):
            box = d.m["read_box"](shaded_input(text, colour))
            d.check(f"Shaded Codex input, {colour}, {text!r}", box and not box["above"]
                    and d.m["squash"](box["text"]) == d.m["squash"](text), box)
    pane.draw = lambda: shaded_input(pane.text)
    a = d.draft("green", "First version.\nDo not send.")
    b = d.draft("green", "Read only.")
    d.check("I can draft and revise in a shaded box without Enter", a[0] == b[0] == 0 and pane.text == "Read only."
            and not d.submitted(), (a, b))
    for edited in ("Read  only.", "Read\nonly.", " Read only.", "Read only. With my edit.", "Read only.\nAnother line."):
        pane.text = edited
        start = len(d.events)
        code, out = d.draft("green", "Replace it.")
        d.check("Do not erase my change " + repr(edited), code and len(d.events) == start and pane.text == edited, out)

    pane.text, pane.agent = "Read only.", "shell"
    start = len(d.events)
    code, out = d.cli("cancel", "green")
    d.check("Cancel cannot erase a stale draft in a shell", code == 0 and len(d.events) == start and pane.text == "Read only.", out)


@case
def narrow_claude(d):
    p = d.pane(91)
    p.draw = lambda: "─────── checker-claude ─\n❯\u00a0" + p.text + "\n" + "─" * 24 + "\n  ⏵⏵ auto mode on"
    code, out = d.draft("blue", "Read this.")
    d.check("Claude with a short named border takes a draft", code == 0 and p.text == "Read this.", out)


@case
def unsafe_boxes(d):
    p = d.pane(92)
    real = shaded_input()
    old = p.draw()
    for label, screen in [
        ("plain prompt", "› Ask Codex to do anything\n"),
        ("shell with padded lines", " " * 99 + "\n› " + " " * 97 + "\n" + " " * 99),
        ("no upper frame", real.split("\n", 1)[1]),
        ("no lower frame", "\n".join(real.splitlines()[:2])),
        ("changed background", real.replace("48;5;235m›", "48;5;234m›")),
        ("stale ruled history then a question", old + "\nDo you want to proceed?\n  1. Yes\n  2. No"),
        ("stale shaded history then a short question", real + "Approve? [y/N]"),
        ("stale shaded history then a picker", real + "\n› 1. Yes, proceed\nPress enter to confirm or esc to cancel"),
        ("unrelated dim content", real.replace("Ask Codex to do anything", "My private draft")),
        ("a draft after a different old box", old + "\n" + shaded_input("My notes")),
        ("part of a draft", shaded_input("↑ hidden first lines\nfinal line")),
        ("only spaces in place of the hint", shaded_input("   ")),
        ("visible text on a continuation", shaded_input("\nMy draft")),
    ]:
        p.draw = lambda: screen
        start = len(d.events)
        code, out = d.draft("green", "Must stay out.")
        d.check("Zero key events for " + label, code and len(d.events) == start, out)
    p.draw = lambda: real
    p.busy = True
    start = len(d.events)
    code, out = d.draft("green", "Wait.")
    d.check("Shaded but busy stays untouched", code and len(d.events) == start and "still working" in out, out)
    p.busy, p.agent = False, "shell"
    code, out = d.draft("green", "Never.")
    d.check("The same exact shaded screen in a shell is unsafe", code and len(d.events) == start, out)


@case
def partial_boxes(d):
    m = d.m
    box = m["read_box"](shaded_input("Last line one\nLast line two", footer=""))
    d.check("A full-height suffix with no arrow cannot authorize erasure",
            box and box["above"] and not m["owned"](box, "Last line one\nLast line two"), box)
    d.check("No top or prompt in clipped Claude", m["read_box"]("  end of a longer message\n" + "─"*45 + "\n  ⏵⏵ auto mode on") is None)
    for screen in json.loads((PROGRAM.parent / "review" / "screens.json").read_text()):
        if screen["typed"] and not screen.get("partly"):
            box = m["read_box"](screen["ansi"])
            d.check("Own intact draft, including wraps and padding, " + screen["what"],
                    box and m["owned"](box, screen["typed"]))
    p = d.pane(91)
    p.text = " ".join(f"word{i}" for i in range(260))
    d.check("An intact long draft may wrap with a space on the next row", m["owned"](m["read_box"](p.draw()), p.text))
    p.text = ""
    d.draft("blue", "Read only.")
    p.text = "Read  only."
    before = len(d.events)
    code, out = d.draft("blue", "New draft.")
    d.check("Space edits in a ruled box also survive", code and len(d.events) == before and p.text == "Read  only.", out)
    p.text = "Read\nonly."
    code, out = d.draft("blue", "New draft.")
    d.check("A hard break in a short request survives", code and len(d.events) == before and p.text == "Read\nonly.", out)
    p.text, p.agent = "Read only.", "shell"
    p.draw = lambda: RULE + "\n❯\u00a0Read only.\n" + RULE + "\n"
    code, out = d.cli("cancel", "blue")
    d.check("Cancel in a shell with a stale, ruled draft sends no keys", code == 0 and len(d.events) == before
            and p.text == "Read only.", out)


@case
def claude_suggestion(d):
    p = d.pane(91)
    phrase = "Show how to put the rows in order"
    # Simulate the same per-word faint style and plain spaces as the saved Claude hint.
    hint = " ".join("\x1b[0;2m" + word + "\x1b[m" for word in phrase.split())
    def draw():
        body = p.text.replace("\n", "\n  ") or hint
        return "Previous reply.\n" + RULE + "\n❯\xa0" + body + "\n" + RULE + "\n  ⏵⏵ auto mode on"
    p.draw = draw
    box = d.m["read_box"](draw())
    d.check("Free-form dim Claude suggestion is empty", box and not box["text"].strip(), box)
    p.text = ""
    a = d.draft("blue", "Check  these rows.")
    b = d.draft("blue", "Read only.")
    d.check("Draft and revise as the suggestion reappears when cleared", a[0] == b[0] == 0
            and p.text == "Read only." and not d.submitted(), (a, b))
    for text in ("Read  only.", " Read only.", "Read\nonly.", "Read only. " + hint):
        p.text = text
        before = len(d.events)
        code, out = d.draft("blue", "Do not replace.")
        d.check("Keep my Claude edit " + repr(text[:13]), code and len(d.events) == before and p.text == text, out)
    for label, text in [
        ("same words in plain text", phrase),
        ("typed prefix and dim suffix", "Show  how " + hint),
        ("space before a dim suggestion", " " + hint),
        ("space before a dim Try hint", ' \x1b[2mTry "this"\x1b[m'),
        ("grey foreground without faint styling", "\x1b[38;5;248m" + phrase + "\x1b[m"),
        ("typed words after a dim suggestion", hint + " my note"),
        ("dim choice in a box", "\x1b[2m1. Yes\n  2. No\x1b[m"),
    ]:
        p.text = text
        before = len(d.events)
        code, out = d.draft("blue", "Keep out.")
        d.check("No keys for " + label, code and p.text == text
                and len(d.events) == before, out)


@case
def status_footer(d):
    title = "  gpt-5.2-codex · /lab/work · \x1b[38;5;116mIs this ready?\x1b[m"
    help_rows = "  ! for shell mode\n  / for commands\n  @ for file paths\n  /btw for side question\n  /keybindings to customize"
    cl, cx = d.pane(91), d.pane(92)
    claude, codex = cl.draw, cx.draw
    for label, screen in [
        ("Claude expanded shortcuts", claude() + "\n" + help_rows),
        ("Codex session title", codex() + " · Is this ready?"),
        ("Long Codex footer without a title", codex() + "\n" + help_rows),
        ("Codex title containing question wording", codex() + " · Do you want to compare files?"),
        ("Question mark after an abbreviation in a title", codex() + " · Why Y/N?"),
        ("Shaded Codex session title", shaded_input(footer=title)),
        ("Shaded Codex long footer", shaded_input(footer=help_rows)),
    ]:
        box = d.m["read_box"](screen)
        d.check(label + " leaves the box visible", box and not box["text"].strip(), box)
    cl.draw = lambda: claude() + "\n" + help_rows
    cx.draw = lambda: codex() + " · Is this ready?"
    for p, name in [(cl, "blue"), (cx, "green")]:
        rc, out = d.draft(name, "Read only.")
        d.check(name + " takes a draft with status text", not rc and p.text == "Read only." and not d.submitted(), out)
        p.text = "Read  only."
        before = len(d.events)
        rc, out = d.draft(name, "Replace it.")
        d.check(name + " preserves an extra space even with status text", rc and len(d.events) == before
                and p.text == "Read  only.", out)
    cx.text = ""
    cx.draw = lambda: shaded_input(cx.text, footer=title + "\n" + help_rows)
    rc, out = d.draft("green", "New draft.")
    d.check("A shaded editor with both a question title and long footer accepts a draft",
            not rc and cx.text == "New draft." and not d.submitted(), out)


@case
def footer_questions(d):
    p = d.pane(92)
    draw = p.draw
    for question in ("Approve? [y/N]", "Continue?", "Do you want to proceed?", "Would you like to retry?",
                     "● Do you want to proceed?", "Trust this folder?", "Approval required: Do you want to proceed?",
                     "Press Y to proceed or N to cancel", "Press enter to confirm", "› 1. Yes", "1. Yes\n2. No", "esc to cancel"):
        p.text = ""
        p.draw = lambda: draw() + " · Is this ready?\n  1 warning\n  context 82%\n  /help\n  branch main\n  " + question
        before = len(d.events)
        code, out = d.draft("green", "Never type into a question.")
        d.check("A later choice blocks all keys, even below a long footer " + repr(question),
                code and not p.text and len(d.events) == before, out)


@case
def real_screens(d):
    path = PROGRAM.parent / "review" / "screens.json"
    if not path.exists():
        return d.check("Saved samples of real Claude and Codex screens are there", False)
    for s in json.loads(path.read_text()):
        box = d.m["read_box"](s["ansi"])
        got = None if box is None else d.m["squash"](box["text"]).replace("↑", "")
        want = s["typed"]
        ok = got is None if want is None else got == d.m["squash"](want) if not s.get("partly") else box["above"] and bool(got) and d.m["squash"](want).endswith(got)
        if want is None:
            ok = ok and bool(d.m["ASKING"].search("".join(c for c, _ in d.m["cells"](s["ansi"]))))
        d.check(f"Real screen, {s['what']}: " + ("recognised as a question to me, not a message box" if want is None else "read as empty" if not want else "only the end shows, and it says so" if s.get("partly") else "read exactly"), ok, got)


# ------------------------------------------------ 4. looking ahead and reading

@case
def preview(d):
    d.draft()
    d.draft(text="The corrected draft")
    status, text = d.cli("preview", "blue")
    d.check("Preview uses the newest saved draft and does not send to the pane", status == 0 and "The corrected draft" in text and not d.submitted() and d.pane(91).text == "The corrected draft")
    d.check("It is labelled as made up and says which company saw it", text.startswith("[MADE UP") and "Anthropic" in text)
    calls = len(d.fast_saw)
    d.check("Asking for the same preview again is instant, with no second look by a model", "The corrected draft" in d.cli("preview", "blue")[1] and len(d.fast_saw) == calls)
    d.draft(text="Third wording")
    d.on_fast = lambda: (setattr(d, "on_fast", None), d.draft(text="Changed while it ran"))
    text = d.cli("preview", "blue")[1]
    d.check("A preview of an older version is thrown away, and revising didn't have to wait for it", "Dropped" in text and "Third wording" not in text and d.pane(91).text == "Changed while it ran", text)
    d.check("The next preview is about the new version", "Changed while it ran" in d.cli("preview", "blue")[1])


@case
def flow(d):
    p = d.helper("mate", text="Compare the two, like in the pricing example.")
    d.cli("preview", "mate")
    d.say("That was just an example. Shorter.")
    d.draft("mate", "Compare the two.")
    d.say("Yes, that's what I meant.")
    d.say("Actually, leave it.")
    out = d.cli("cancel", "mate")[1]
    d.check("Preview, 'just an example', agree, then leave it: nothing was ever sent", not d.submitted() and p.text == "" and d.jobs()[0]["state"] == "cancelled" and "Nothing was sent" in out)


@case
def companies(d):
    d.helper("mate")
    d.check("A draft for Claude is never shown to OpenAI", d.cli("preview", "mate", "--by", "codex")[0] != 0 and not d.fast_saw)
    d.helper("astra", "codex")
    d.check("A draft for Codex may be", d.cli("quick", "astra", "--by", "codex")[0] == 0 and d.fast_saw[-1][2] == "codex")


@case
def answers_with_preview(d):
    p = d.helper("mate")
    d.fast_text = "GUESS: option A wins"
    d.cli("preview", "mate")
    d.enter(p)
    d.reply(p, "Option B wins")
    out = d.cli("answer", "mate")[1]
    d.check("The real answer comes with the preview I saw, clearly apart", out.index("MADE-UP preview") < out.index("GUESS") < out.index("THE REAL ANSWER") < out.index("Option B wins"), out)


@case
def recall(d):
    d.say("I want to compare battery makers for the shed.")
    d.draft(text="Compare three battery makers for a garden shed.")
    d.say("shorter")
    d.check("Looking through my other chats needs my say-so", all(d.cli(*c)[0] != 0 for c in (["alike"], ["look"], ["find", "x"])) and not d.fast_saw)
    d.cli("alike", "--ok")
    body = d.fast_saw[-1][1]
    d.check("'Asked before?' uses my first words and the draft, not just 'shorter'", "for the shed" in body and "garden shed" in body and "shorter" in body, body)


@case
def quiet_glance(d):
    root = d.root / "chats" / "proj"
    root.mkdir(parents=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    rows = [{"type": "ai-title", "aiTitle": "Unrelated chat"}] + [x for i in range(4) for x in ({"type": "user", "timestamp": stamp, "message": {"content": f"question {i}"}}, {"type": "assistant", "timestamp": stamp, "message": {"content": [{"type": "text", "text": f"SECRET {i}"}], "stop_reason": "end_turn"}})]
    (root / "abcd1234.jsonl").write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows))
    d.m["ROOTS"] = [("Test", str(root.parent))]
    d.check("My other chats stay out of what it sees with each message", "SECRET" not in d.say("hello"))
    out = d.cli("read", "abcd")[1]
    d.check("Reading one chat says when there is more before it", "SECRET 3" in out and "SECRET 0" not in out and "There are earlier ones" in out, out)
    d.check("And the rest can be reached", "SECRET 0" in d.cli("read", "abcd", "-n", "10")[1])


@case
def file_end(d):
    path = d.root / "long.txt"
    path.write_text("x" * 120001 + "\nFinal correction.")
    output = d.cli("see", str(path))[1]
    d.check("File reader shows the end or reports the cut", "NOT SHOWN HERE" in output and "page" in output.lower())
    pages = int(re.search(r"PAGE 1 OF (\d+)", output).group(1))
    each = [d.cli("see", str(path), "--page", str(n))[1] for n in range(1, pages + 1)]
    d.check("Every part can be reached, and no page is long enough to be cut again", "2: Final correction." in each[-1] and all(len(x) < 29000 for x in each) and sum(x.count("x") for x in each) >= 120001)
    d.check("One line can be checked by its number", d.cli("see", str(path), "--lines", "2")[1].strip() == "2: Final correction.")


@case
def closed_folders(d):
    (d.root / "my-family-notes").mkdir()
    f = d.root / "my-family-notes" / "a.txt"
    f.write_text("private")
    out = d.cli("see", str(f))[1]
    code, _ = d.draft(text=f"Read {f} and sum it up")
    d.check("Folders I keep closed are not read, and not named in a request", "private" not in out and "closed" in out and code != 0 and not d.events)


@case
def old_thread(d):
    # Use synthetic pre-v1 rows only. Never read a saved conversation in an offline test.
    d.m["note"](kind="sent", name="earlier", sid="prior", block="91", request="An earlier request.")
    d.m["note"](kind="answer", name="earlier", sid="prior", answer="An earlier result.")
    with patch.dict(os.environ, MYDIVE_PROGRAM=""):
        out = d.cli("thread", "-n", "50", seat="")[1]
        reply = d.cli("answer", "earlier", seat="")[1]
    d.check("Legacy history and replies are still available directly from the terminal",
            "An earlier request." in out and "An earlier result." in out and "An earlier result." in reply)
    d.check("An assistant cannot see legacy records with no identifiable owner",
            "An earlier" not in d.cli("thread")[1] and d.cli("answer", "earlier")[0] != 0)


@case
def old_helper(d):
    d.m["note"](kind="sent", name="from-before", sid="legacy", block="91", request="An old question")
    code, out = d.cli("done", "legacy", json.dumps({"type": "agent-turn-complete", "turn-id": "z", "input-messages": ["something I typed there"], "last-assistant-message": "Still talking"}))
    with patch.dict(os.environ, MYDIVE_PROGRAM=""):
        reply = d.cli("answer", "from-before", seat="")[1]
    d.check("A helper opened before v1 can report to the terminal without creating a job",
            code == 0 and not out and not d.jobs() and "Still talking" in reply)
    d.check("An unmatched reply does not go to another conversation",
            "Still talking" not in d.cli("answer", "from-before", seat="two")[1])


if __name__ == "__main__":
    for f in cases:
        if not ONLY or ONLY in f.__name__.lower():
            run(f)
    print(f"\n{sum(results)} passed, {len(results) - sum(results)} to review.")
    sys.exit(0 if all(results) else 1)
