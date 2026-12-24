#pragma once

#include <algorithm>
#include <atomic>
#include <memory>

#include "types.h"

enum TTFlag : u8 { TT_NONE, TT_UPPER, TT_LOWER, TT_EXACT };

struct TTEntry {
    u64 key;
    Move move;
    std::int16_t score;
    std::int16_t eval;
    u8 depth;
    u8 flag; // low 2 bits TTFlag, high 6 bits generation
};

// Shared by every search thread without locks. Each slot is two atomic words,
// the payload and the key XORed with that payload, so a slot half-overwritten
// by another thread no longer matches its key and reads as a miss.
class TranspositionTable {
public:
    TranspositionTable() { resize(64); }

    // Throws std::bad_alloc, leaving the current table in place, if the memory isn't there.
    void resize(size_t mb) {
        size_t count = mb * 1024 * 1024 / sizeof(Slot);
        size_t pow2 = 1;
        while (pow2 * 2 <= count) pow2 *= 2;
        table = std::make_unique<Slot[]>(pow2);
        mask = pow2 - 1;
    }
    void clear() {
        for (size_t i = 0; i <= mask; i++) {
            table[i].check.store(0, std::memory_order_relaxed);
            table[i].data.store(0, std::memory_order_relaxed);
        }
    }
    // Call before the search threads start.
    void new_search() { generation = (generation + 1) & 63; }

    bool probe(u64 key, TTEntry& out) const {
        out = read(key & mask);
        return out.key == key && (out.flag & 3);
    }

    void store(u64 key, Move move, int score, int eval, int depth, TTFlag flag) {
        TTEntry e = read(key & mask);
        const bool sameKey = e.key == key;
        if (!sameKey || flag == TT_EXACT || depth + 3 >= e.depth || (e.flag >> 2) != generation) {
            if (move != NO_MOVE || !sameKey) e.move = move;
            const u64 data = u64(e.move) | u64(u16(score)) << 16 | u64(u16(eval)) << 32 |
                             u64(u8(std::max(depth, 0))) << 48 | u64(u8(flag | (generation << 2))) << 56;
            Slot& s = table[key & mask];
            s.data.store(data, std::memory_order_relaxed);
            s.check.store(key ^ data, std::memory_order_relaxed);
        }
    }

    // Permille of a sample of entries written in the current search.
    int hashfull() const {
        int used = 0;
        for (size_t i = 0; i < 1000 && i <= mask; i++) {
            const u8 flag = read(i).flag;
            used += (flag & 3) && (flag >> 2) == generation;
        }
        return used;
    }

private:
    struct Slot {
        std::atomic<u64> check{0}; // key ^ data
        std::atomic<u64> data{0};
    };

    TTEntry read(size_t i) const {
        const u64 data = table[i].data.load(std::memory_order_relaxed);
        const u64 check = table[i].check.load(std::memory_order_relaxed);
        return {check ^ data, Move(data), std::int16_t(data >> 16), std::int16_t(data >> 32), u8(data >> 48),
                u8(data >> 56)};
    }

    std::unique_ptr<Slot[]> table;
    size_t mask = 0;
    u8 generation = 0;
};

// Mate scores are stored relative to the node so they stay valid when the
// same position is reached at a different ply.
inline int score_to_tt(int s, int ply) { return s >= MATE_BOUND ? s + ply : s <= -MATE_BOUND ? s - ply : s; }
inline int score_from_tt(int s, int ply) { return s >= MATE_BOUND ? s - ply : s <= -MATE_BOUND ? s + ply : s; }
