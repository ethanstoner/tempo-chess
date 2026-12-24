#pragma once

#include <atomic>
#include <chrono>
#include <memory>
#include <vector>

#include "position.h"
#include "tt.h"

struct Limits {
    int depth = MAX_PLY - 1;
    i64 nodes = 0;
    i64 movetime = -1;      // -1: not given; 0 is a real, empty budget
    i64 time[2] = {-1, -1}; // likewise
    i64 inc[2] = {0, 0};
    int movestogo = 0;
    bool infinite = false;
    std::vector<Move> searchmoves; // root moves to consider; empty means all
};

struct SearchResult {
    Move best = NO_MOVE;
    int score = 0;
    int depth = 0;
    i64 nodes = 0;
};

// State every search thread shares: the hash table and the stop signal.
struct SharedState {
    TranspositionTable tt;
    std::atomic<bool> stop{false};
};

class Search {
public:
    // Without a SharedState the search owns a private one (bench, tuner).
    explicit Search(SharedState* shared = nullptr, int id = 0);
    Search(const Search&) = delete;
    Search& operator=(const Search&) = delete;

    SearchResult go(Position& pos, const Limits& limits, bool verbose);
    void clear();
    int quiet_score(Position& pos); // quiescence score, side to move's view
    i64 node_count() const { return publishedNodes.load(std::memory_order_relaxed); }
    TranspositionTable& table() { return tt; }

    // Other threads' node counts, for the "nodes"/"nps" the main thread reports.
    const std::vector<std::unique_ptr<Search>>* pool = nullptr;
    int moveOverhead = 50;

private:
    std::unique_ptr<SharedState> owned;
    SharedState& shared;
    TranspositionTable& tt;
    std::atomic<bool>& stop;
    const int id;
    std::atomic<i64> publishedNodes{0};
    i64 total_nodes() const;

    int negamax(Position& pos, int alpha, int beta, int depth, int ply, bool doNull);
    int qsearch(Position& pos, int alpha, int beta, int ply);
    void score_moves(const Position& pos, MoveList& list, int* scores, Move ttMove, int ply) const;
    void update_quiet(const Position& pos, int ply, Move m, int bonus);
    int quiet_score(const Position& pos, int ply, Move m) const;
    int* cont_entry(int ply, int back);
    const int* cont_entry(int ply, int back) const;
    void check_limits();
    // Depth 1 always finishes, however early the stop, so there is a searched move to play.
    bool stopped() const { return stop && rootDepth > 1; }
    bool allowed_at_root(Move m) const;
    i64 elapsed() const;

    Limits limits;
    std::chrono::steady_clock::time_point start;
    i64 softLimit = 0, hardLimit = 0;
    i64 nodes = 0;
    int seldepth = 0;
    int rootDepth = 0;
    Move rootBest = NO_MOVE;

    Move killers[MAX_PLY][2] = {};
    int history[2][64][64] = {};
    // Continuation history: [previous piece][previous to][piece][to], so a
    // quiet move is scored by how it fared as a reply to the moves before it.
    std::vector<int> contHist = std::vector<int>(12 * 64 * 12 * 64, 0);
    int movedPiece[MAX_PLY + 1] = {};
    int movedTo[MAX_PLY + 1] = {};
    int staticEval[MAX_PLY] = {};
    Move pv[MAX_PLY][MAX_PLY] = {};
    int pvLen[MAX_PLY] = {};
};

// Lazy SMP: every thread searches the same root with its own move-ordering
// tables, and they cooperate only through the shared hash table. Thread 0
// owns the clock and reports; the others stop when it does.
class Engine {
public:
    Engine() { set_threads(1); }
    void set_threads(int n);
    SearchResult go(Position& pos, const Limits& limits, bool verbose);
    void clear();

    // The caller arms the engine before handing go() to a thread. A stop that
    // arrives before that thread is running then still ends the search.
    void arm() { stopRequested = false; }
    void request_stop() {
        stopRequested = true;
        shared.stop = true;
    }
    bool stop_requested() const { return stopRequested; }

    SharedState shared;
    int moveOverhead = 50;

private:
    std::atomic<bool> stopRequested{false};
    std::vector<std::unique_ptr<Search>> workers;
};

void init_search();
