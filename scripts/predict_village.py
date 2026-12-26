"""THROWAWAY: which place the next-village job will name, by the game's and the mod's own arithmetic. It only predicts."""
import math
M, W = (1 << 48) - 1, (1 << 64) - 1
def s64(v): v &= W; return v - (1 << 64) if v >> 63 else v
def s32(v): v &= 0xffffffff; return v - (1 << 32) if v >> 31 else v


class Random:
    """java.util.Random"""
    def __init__(self, seed): self.s = (seed ^ 0x5DEECE66D) & M
    def bits(self, n): self.s = (self.s * 0x5DEECE66D + 11) & M; return s32(self.s >> (48 - n))
    def int(self, n):
        if n & (n - 1) == 0: return (n * self.bits(31)) >> 31
        while True:
            b = self.bits(31); v = b % n
            if b - v + n - 1 < 1 << 31: return v
    def long(self): return s64((self.bits(32) << 32) + self.bits(32))


def text_hash(text):
    v = 0
    for c in text: v = v * 31 + ord(c)
    return s32(v)


SEED, SPACING, SEPARATION, SALT = text_hash("sickos"), 34, 8, 10387312   # level-seed and Minecraft's own village placement
def region(x, z): return (math.floor(x) >> 4) // SPACING, (math.floor(z) >> 4) // SPACING
def place(rx, rz):
    """The one chunk of a region where a village may stand: its first block, as /locate names it."""
    r = Random(s64(rx * 341873128712 + rz * 132897987541 + SEED + SALT)); return (rx * SPACING + r.int(SPACING - SEPARATION)) * 16, (rz * SPACING + r.int(SPACING - SEPARATION)) * 16


def next_village(board, x, z, day, rank=2, job="neighbor_courier", far=2048):
    """The region a board offers its next-village job to; the founding job draws from the same nearest ring first. `board` is its saved id, four ints."""
    a, b, c, d = (v & 0xffffffff for v in board)
    r = Random((SEED ^ (a << 32 | b) ^ (c << 32 | d) ^ day ^ text_hash("dynamiccontracts:" + job)) & W); order = r.long()
    m = (order + 0x9E3779B97F4A7C15) & W; m = ((m ^ m >> 30) * 0xBF58476D1CE4E5B9) & W; m = ((m ^ m >> 27) * 0x94D049BB133111EB) & W; m ^= m >> 31
    ox, oz = region(x, z); ring = [(ox + i, oz + j) for i in (-1, 0, 1) for j in (-1, 0, 1) if i or j]; r = Random(m)
    for i in range(7, 0, -1): j = r.int(i + 1); ring[i], ring[j] = ring[j], ring[i]
    for one in ring:
        px, pz = place(*one)
        if 128 <= math.hypot(px + 8 - x, pz + 8 - z) <= 2048 * rank: return one
