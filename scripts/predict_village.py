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


# ---- rank 3: the regional delivery and the long-distance race, by the same arithmetic
def _offer(board, day, job):
    a, b, c, d = (v & 0xffffffff for v in board)
    return Random((SEED ^ (a << 32 | b) ^ (c << 32 | d) ^ day ^ text_hash("dynamiccontracts:" + job)) & W)
def _ring(order, ox, oz, ring):
    m = (order + ring * 0x9E3779B97F4A7C15) & W; m = ((m ^ m >> 30) * 0xBF58476D1CE4E5B9) & W; m = ((m ^ m >> 27) * 0x94D049BB133111EB) & W; m ^= m >> 31
    all_ = [(ox + i, oz + j) for i in range(-ring, ring + 1) for j in range(-ring, ring + 1) if max(abs(i), abs(j)) == ring]; r = Random(m)
    for i in range(len(all_) - 1, 0, -1): j = r.int(i + 1); all_[i], all_[j] = all_[j], all_[i]
    return all_
def _village(order, x, z, rings, lo, hi, used=()):
    for ring in rings:
        for one in _ring(order, *region(x, z), ring):
            px, pz = place(*one)
            if one not in used and lo <= math.hypot(px + 8 - x, pz + 8 - z) <= hi: return one
def regional(board, x, z, day, rank=3):
    """The two regions of a regional delivery: where the parcel waits, and who gets it."""
    r = _offer(board, day, "regional_courier"); pickup = _village(r.long(), x, z, [1], 128, 2048 * rank)
    return pickup, _village(r.long(), x, z, range(2, min(5, rank + 1) + 1), 512, 5000 * rank, (pickup,))
def race(board, x, z, day, rank=3):
    """The four checkpoints of a long-distance race."""
    r = _offer(board, day, "regional_race"); spots = []
    while len(spots) < 4:
        angle = ((r.bits(26) << 27) + r.bits(27)) * 2. ** -53 * math.pi * 2; far = 256 + r.int(1400 * rank - 255)
        q = x + math.floor(math.cos(angle) * far + .5), z + math.floor(math.sin(angle) * far + .5)
        if all(math.dist(q, s) >= 12 for s in spots): spots.append(q)
    return spots
def ring(x, z, n, dimension="minecraft:overworld"):
    """Dynamic Contracts 0.1.0-beta.4 (public source, RingMath): the places of the one ring that the rank names, in their fixed order.
    The first that isn't ocean is the goal; a second goal of the same job is the next one that isn't."""
    ox, oz = region(x, z); seed = SEED & W; G = 0x9E3779B97F4A7C15
    def mix(v): v &= W; v = ((v ^ v >> 30) * 0xBF58476D1CE4E5B9) & W; v = ((v ^ v >> 27) * 0x94D049BB133111EB) & W; return v ^ v >> 31
    for part in (text_hash(dimension), ox, oz): seed = (mix(seed + G) ^ (part & W)) & W
    return _ring(mix(seed), ox, oz, n)
def tour(points): return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


if __name__ == "__main__":     # how far does a race really go, and how fast must a player be?
    import random
    dice = random.Random(1)
    for rank in (3, 4, 5):
        far = sorted(tour([(0, 0)] + race([dice.getrandbits(32) for _ in range(4)], 0, 0, 5, rank)) for _ in range(20000))
        print(f"rank {rank}: a race is {far[2000]:.0f} / {far[10000]:.0f} / {far[18000]:.0f} blocks long (10% / half / 90%), "
              f"{far[10000] / 1800:.1f} blocks a second for the half; within 30 minutes walking straight (4.3/s) {sum(f <= 7770 for f in far) / 200:.1f}%, sprinting (5.6/s) {sum(f <= 10100 for f in far) / 200:.1f}%")
