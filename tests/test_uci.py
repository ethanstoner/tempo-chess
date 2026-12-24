"""UCI robustness and rules tests.

Each case starts a fresh engine and reads it through a thread, so a hang or a
crash is reported as a failure instead of blocking the run.

- Protocol: a "stop" sent right after "go" is honoured, "go infinite" never
  answers early, zero clocks are not treated as "no limit", searchmoves works,
  and the process exits when its input closes.
- Bad input: malformed or impossible FENs never crash or yield illegal moves.
- Rules: checkmate on the 100th half-move beats the fifty-move rule.
- Play: short self-play games on 1 and 4 threads contain only legal moves and
  legal principal variations.

Usage: python tests/test_uci.py [path/to/tempo]
"""

import queue
import random
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import chess

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENGINE = ROOT / "build" / ("tempo.exe" if sys.platform == "win32" else "tempo")
ENGINE = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ENGINE).resolve()


class Died(Exception):
    pass


class Engine:
    def __init__(self):
        self.p = subprocess.Popen([str(ENGINE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.p.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def send(self, cmd):
        try:
            self.p.stdin.write(cmd + "\n")
            self.p.stdin.flush()
        except OSError:
            pass  # a dead engine is reported by the next read

    def read_until(self, prefix, timeout=5.0):
        out, end = [], time.monotonic() + timeout
        while True:
            try:
                line = self.lines.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                raise TimeoutError(f"no '{prefix}' within {timeout} s") from None
            if line is None:
                raise Died(f"engine exited with code {self.p.wait()}")
            out.append(line)
            if line.startswith(prefix):
                return out

    def bestmove(self, timeout=5.0):
        return self.read_until("bestmove", timeout)[-1].split()[1]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.p.kill()
        self.p.wait()


def test_stop_right_after_go():
    for _ in range(20):
        with Engine() as e:
            e.send("position startpos\ngo infinite\nstop")
            out = e.read_until("bestmove")
            assert chess.Move.from_uci(out[-1].split()[1]) in chess.Board().legal_moves
            # Depth 1 always completes, so the answer is a searched move.
            assert " pv " + out[-1].split()[1] in out[-2], out


def test_infinite_waits_for_stop():
    # Mated, stalemated and quickly solved positions all exhaust the search.
    for fen in ("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1", "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"):
        with Engine() as e:
            e.send(f"position fen {fen}\ngo infinite")
            try:
                e.read_until("bestmove", 1.0)
            except TimeoutError:
                pass
            else:
                raise AssertionError(f"bestmove before stop: {fen}")
            e.send("stop")
            assert e.bestmove() == "0000"


def test_empty_clock_still_moves():
    for go in ("wtime 0 btime 1000", "wtime -1 btime 1000", "movetime -1", "nodes 0", "wtime", "wtime 0 btime 0 winc 100 binc 100", "movetime 0",
               "wtime 1 btime 1 movestogo 1"):
        with Engine() as e:
            e.send("isready")
            e.read_until("readyok")
            t0 = time.monotonic()
            e.send(f"position startpos\ngo {go}")
            e.bestmove()
            assert time.monotonic() - t0 < 0.5, f"go {go} took too long"


def test_searchmoves():
    with Engine() as e:
        e.send("position startpos\ngo depth 6 searchmoves a2a3 h2h3")
        assert e.bestmove() in ("a2a3", "h2h3")
        e.send("position startpos\ngo searchmoves a2a3 depth 4")
        assert e.bestmove() == "a2a3"


def test_exits_when_input_closes():
    for go, answers in (("go depth 6", True), ("go infinite", False), ("go", False)):
        p = subprocess.Popen([str(ENGINE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            out, _ = p.communicate(f"position startpos\n{go}\n", timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            raise AssertionError(f"still running 5 s after stdin closed during '{go}'") from None
        assert p.returncode == 0
        assert "bestmove" in out or not answers


def test_impossible_fens():
    fens = [
        "4k3/8/8/8/8/8/8/3K4 w KQkq - 0 1",      # castling rights without king or rooks at home
        "r3k2r/8/8/8/8/8/8/4K3 w KQkq - 0 1",    # white rights without rooks
        "4k3/8/8/8/3P4/8/8/4K3 b - e5 0 1",      # en-passant square on the wrong rank
        "4k3/8/8/3P4/8/8/8/4K3 w - e6 0 1",      # no pawn to take en passant
        "4k3/8/8/3P4/8/8/8/4K3 w - zz 0 1",      # not a square
        "4k3/8/8/3P4/8/8/8/4K3 w - ~~ 0 1",
        "P3k3/8/8/8/8/8/8/p3K3 w - - 0 1",       # pawns on the back ranks
        "k7/8/Q1Q1Q1Q1/1Q1Q1Q2/8/Q1Q1Q1Q1/3Q1Q1Q/1Q2QK2 w - - 0 1",  # more queens than promotions allow
        "4k3/8/8/8/8/8/8/4K3 w - - -7 -7",
        "4k3/8/8/8/8/8/8/4K3 w - - 99999999999 99999999999",
        "8/8/8/8/8/8/8/8 w - - 0 1", "4k3/9/8/8/8/8/8/4K3 w - - 0 1", "x", "", "4k3/8/8/8/8/8/8/4K3",
    ]
    for fen in fens:
        with Engine() as e:
            e.send(f"position fen {fen}\nd")
            board = chess.Board(e.read_until("key")[-2])  # what the engine says it is playing
            assert board.status() == chess.STATUS_VALID, f"kept an invalid position for '{fen}': {board.fen()}"
            e.send("go perft 1")
            got = {line.split(":")[0] for line in e.read_until("NPS") if ": 1" in line and len(line) < 9}
            assert got == {m.uci() for m in board.legal_moves}, f"wrong moves for '{fen}'"
            e.send("go depth 6")
            assert chess.Move.from_uci(e.bestmove()) in board.legal_moves


def test_illegal_move_is_reported():
    with Engine() as e:
        e.send("position startpos moves e2e4 e2e4 e7e5\nd")
        out = e.read_until("key")
        assert any(line.startswith("info string") and "e2e4" in line for line in out)


def test_mate_beats_fifty_move_rule():
    with Engine() as e:
        # Rd8 is mate and also the 100th half-move without a pawn move or capture.
        e.send("position fen 6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 99 80\ngo depth 6")
        out = e.read_until("bestmove")
        assert out[-1] == "bestmove d1d8" and "score mate 1" in out[-2], out[-2:]
        # Any other quiet move on the 100th half-move is still a draw.
        e.send("ucinewgame\nposition fen 7k/8/8/8/8/8/8/KR6 w - - 99 80\ngo depth 6")
        assert "score cp 0" in e.read_until("bestmove")[-2]


def test_switching_evaluation_starts_clean():
    def run(e):
        e.send("position startpos\ngo depth 9")
        return e.read_until("bestmove", 20)[-2].split(" time ")[0].split(" nps ")[0]

    with Engine() as e:
        e.send("setoption name UseNNUE value false")
        fresh = run(e)
    with Engine() as e:
        run(e)
        e.send("setoption name usennue value false")  # option names are case-insensitive
        assert run(e) == fresh


def test_bench_is_a_fixed_signature():
    cli = subprocess.run([str(ENGINE), "bench", "6"], capture_output=True, text=True, timeout=60).stdout
    with Engine() as e:
        e.send("position startpos\ngo infinite\nbench 6")
        nodes = next(line for line in e.read_until("NPS", 30) if line.startswith("Nodes"))
    assert nodes == cli.splitlines()[0]


def test_self_play_is_legal():
    for threads, games in ((1, 4), (4, 4)):
        with Engine() as e:
            e.send(f"setoption name Threads value {threads}")
            rng = random.Random(threads)
            for _ in range(games):
                e.send("ucinewgame")
                board = chess.Board()
                for _ in range(6):
                    board.push(rng.choice(list(board.legal_moves)))
                start = board.fen()
                played = []
                while not board.is_game_over(claim_draw=True) and len(played) < 200:
                    e.send(f"position fen {start} moves {' '.join(played)}\ngo nodes 4000")
                    out = e.read_until("bestmove")
                    pv = next(line for line in reversed(out) if " pv" in line).split(" pv")[1].split()
                    probe = board.copy()
                    for uci in pv:
                        assert chess.Move.from_uci(uci) in probe.legal_moves, f"illegal pv {pv} in {board.fen()}"
                        probe.push_uci(uci)
                    best = out[-1].split()[1]
                    assert chess.Move.from_uci(best) in board.legal_moves, f"illegal {best} in {board.fen()}"
                    board.push_uci(best)
                    played.append(best)


def test_datagen_creates_its_folder_and_checks_arguments():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "new" / "gen.bin"
        r = subprocess.run([str(ENGINE), "datagen", str(out), "200", "2", "500", "nnue"], capture_output=True,
                           text=True, timeout=120)
        assert r.returncode == 0 and out.stat().st_size >= 200 * 32 and out.stat().st_size % 32 == 0, r.stdout
        for bad in (["x.bin", "0", "1", "500"], ["x.bin", "100", "0", "500"], ["x.bin", "100", "1", "0"]):
            r = subprocess.run([str(ENGINE), "datagen", *bad], capture_output=True, text=True, timeout=10, cwd=tmp)
            assert r.returncode != 0 and "usage" in r.stdout


def main():
    if not ENGINE.is_file():
        sys.exit(f"engine not found: {ENGINE}\nbuild it first: cmake -S . -B build -G Ninja && cmake --build build")
    tests = [(name, fn) for name, fn in globals().items() if name.startswith("test_") and callable(fn)]
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"ok   {name}", flush=True)
        except (AssertionError, TimeoutError, Died, subprocess.TimeoutExpired, StopIteration, OSError) as err:
            failures += 1
            print(f"FAIL {name}: {type(err).__name__} {err}", flush=True)
    print("PASS" if not failures else f"{failures} FAILURE(S)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
