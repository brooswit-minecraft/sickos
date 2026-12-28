package sickostest;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.PriorityQueue;
import java.util.Set;
import net.minecraft.client.Minecraft;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.core.BlockPos;
import net.minecraft.tags.BlockTags;
import net.minecraft.tags.FluidTags;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.monster.EnderMan;
import net.minecraft.world.entity.monster.Enemy;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Blocks;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.properties.BlockStateProperties;
import net.minecraft.world.level.chunk.LevelChunk;
import net.minecraft.world.level.chunk.status.ChunkStatus;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.AABB;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.phys.shapes.CollisionContext;
import net.minecraft.world.phys.shapes.VoxelShape;

/** THROWAWAY: the eyes of a walking test player. It looks and plans a way over the land the client has; it moves and presses nothing. */
final class Walk {
    private static final Path STATE = Path.of("probe-state"), WAY = Path.of("probe-way");
    private static final double HALF = .3, TALL = 1.8;
    private final Gson gson = new Gson();
    private final Set<String> watched = new HashSet<>();
    private LocalPlayer same;
    private long ticks;
    long frames;                                     // the game takes keys and mouse once per drawn frame
    private double lastX, lastZ, walked, longest;
    private int bodies, setBacks;
    private final java.util.ArrayDeque<double[]> trail = new java.util.ArrayDeque<>();   // where the player stood in the last ten seconds

    void request(Minecraft game, String[] words) throws IOException {
        switch (words[0]) {
            case "watch" -> { watched.clear(); for (int n = 1; n < words.length; n++) watched.add(words[n]); }
            case "start" -> { walked = longest = 0; bodies = setBacks = 0; trail.clear(); }
            case "way" -> put(WAY, way(game, words[1], Double.parseDouble(words[2]), Double.parseDouble(words[3]), Double.parseDouble(words[4]),
                    Double.parseDouble(words[5]), java.util.Arrays.copyOfRange(words, 6, words.length)));
            default -> { }
        }
    }

    void tick(Minecraft game) {
        LocalPlayer player = game.player;
        if (player == null || game.level == null) return;
        if (player != same) { same = player; bodies++; }
        else {
            double step = Math.hypot(player.getX() - lastX, player.getZ() - lastZ);
            // A server that stalled refuses the last steps and puts the player back on one it had taken: that lands on the player's own trail.
            boolean back = step >= 1.2 && trail.stream().anyMatch(p -> Math.hypot(player.getX() - p[0], player.getZ() - p[1]) < .5);
            if (back) { setBacks++; walked -= step; } else { walked += step; longest = Math.max(longest, step); }
        }
        lastX = player.getX(); lastZ = player.getZ();
        trail.addLast(new double[] {lastX, lastZ}); if (trail.size() > 200) trail.removeFirst();
        if (++ticks % 2 != 0) return;
        Map<String, Object> seen = new LinkedHashMap<>();
        seen.put("tick", ticks); seen.put("frame", frames);
        seen.put("at", new double[] {player.getX(), player.getY(), player.getZ()});
        seen.put("eye", player.getEyeY());
        seen.put("yaw", player.getYRot()); seen.put("pitch", player.getXRot());
        seen.put("ground", player.onGround()); seen.put("water", player.isInWater());
        seen.put("health", player.getHealth()); seen.put("food", player.getFoodData().getFoodLevel());
        seen.put("open", game.screen == null ? "none" : game.screen.getClass().getSimpleName());
        seen.put("walked", walked); seen.put("longest", longest); seen.put("setBacks", setBacks); seen.put("bodies", bodies);
        if (game.hitResult instanceof EntityHitResult hit) seen.put("on", hit.getEntity().getUUID().toString());
        else if (game.hitResult instanceof BlockHitResult hit && hit.getType() == net.minecraft.world.phys.HitResult.Type.BLOCK) {
            BlockPos p = hit.getBlockPos(); seen.put("on", p.getX() + " " + p.getY() + " " + p.getZ());
        } else seen.put("on", "");
        Map<String, double[]> found = new HashMap<>();
        if (!watched.isEmpty()) for (Entity e : game.level.entitiesForRendering())
            if (watched.contains(e.getUUID().toString())) {
                var c = e.getBoundingBox().getCenter(); found.put(e.getUUID().toString(), new double[] {c.x, c.y, c.z, e.getY()});
            }
        seen.put("watched", found);
        Map<String, double[]> foes = new HashMap<>();    // what a player would see coming: living monsters close by, not behind a wall
        for (Entity e : game.level.getEntities(player, player.getBoundingBox().inflate(9), e -> e instanceof Enemy && !(e instanceof EnderMan) && e.isAlive()))
            if (player.hasLineOfSight(e)) {
                var c = e.getBoundingBox().getCenter(); foes.put(e.getUUID().toString(), new double[] {c.x, c.y, c.z, e.getY()});
            }
        seen.put("foes", foes);
        if (player.horizontalCollision) seen.put("against", against(game.level, player));
        try { put(STATE, seen); } catch (IOException error) { throw new IllegalStateException(error); }
    }

    /** What a player who runs into something runs into: every block shape and body within a hand's breadth. */
    private static List<String> against(Level level, LocalPlayer player) {
        AABB body = player.getBoundingBox(), wide = body.inflate(.15, 0, .15).setMinY(body.minY + .02); List<String> out = new ArrayList<>();
        for (BlockPos p : BlockPos.betweenClosed(BlockPos.containing(wide.minX, wide.minY - 1, wide.minZ), BlockPos.containing(wide.maxX, wide.maxY, wide.maxZ))) {
            BlockState state = level.getBlockState(p); VoxelShape shape = state.getCollisionShape(level, p, CollisionContext.of(player));
            for (AABB part : shape.toAabbs()) if (part.move(p).intersects(wide)) { out.add(state + " at " + p.toShortString() + " " + shape.bounds()); break; }
        }
        for (Entity e : level.getEntities(player, wide)) out.add(e.getType() + (e.canBeCollidedWith() ? " solid " : " soft ") + e.getBoundingBox());
        return out;
    }

    private void put(Path file, Object what) throws IOException {
        Path part = Path.of(file + "-part");
        Files.writeString(part, gson.toJson(what));
        Files.move(part, file, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
    }

    // ------------------------------------------------------------------ a way over what the client can see

    private record Node(int x, int z, double y, boolean water, boolean door, Node from, double cost, double guess) { }

    private Level level;
    private LocalPlayer walker;
    private final Set<Long> hard = new HashSet<>();                          // places the player was held up at: only when nothing else leads on
    // Like a player, it still knows the land it has walked through; without that it runs to and fro between two dead ends.
    private Level known;
    private final Map<Long, LevelChunk> land = new LinkedHashMap<>(256, .75f, true) {
        @Override protected boolean removeEldestEntry(Map.Entry<Long, LevelChunk> eldest) { return size() > 1500; }
    };
    private long lastKey = Long.MIN_VALUE;
    private LevelChunk last;

    /** The land here as the client has it now, or as it was when the player came by; null where it has never been. */
    private LevelChunk land(int cx, int cz) {
        long key = net.minecraft.world.level.ChunkPos.asLong(cx, cz);
        if (key == lastKey) return last;
        LevelChunk now = level.getChunkSource().getChunk(cx, cz, ChunkStatus.FULL, false) instanceof LevelChunk c && !c.isEmpty() ? c : null;
        if (now != null) land.put(key, now); else now = land.get(key);
        lastKey = key; last = now; return now;
    }

    private BlockState block(BlockPos p) {
        LevelChunk c = land(p.getX() >> 4, p.getZ() >> 4);
        return c == null ? Blocks.AIR.defaultBlockState() : c.getBlockState(p);
    }

    private static boolean opens(BlockState state) {
        return (state.is(BlockTags.WOODEN_DOORS) || state.is(BlockTags.FENCE_GATES)) && !state.getValue(BlockStateProperties.OPEN);
    }

    private static boolean hurts(BlockState state) {
        return state.getFluidState().is(FluidTags.LAVA) || state.is(BlockTags.FIRE) || state.is(BlockTags.CAMPFIRES) || state.is(Blocks.CACTUS)
                || state.is(Blocks.SWEET_BERRY_BUSH) || state.is(Blocks.POWDER_SNOW) || state.is(Blocks.MAGMA_BLOCK) || state.is(Blocks.COBWEB);
    }

    /** No block in the way of a body here. A closed wooden door or gate does not count: the player can open it. */
    private boolean clear(double x, double z, double low, double high) {
        AABB body = new AABB(x - HALF, low + .01, z - HALF, x + HALF, high, z + HALF);
        for (BlockPos p : BlockPos.betweenClosed((int) Math.floor(body.minX), (int) Math.floor(body.minY) - 1, (int) Math.floor(body.minZ),
                (int) Math.floor(body.maxX), (int) Math.floor(body.maxY), (int) Math.floor(body.maxZ))) {
            BlockState state = block(p);
            if (state.isAir()) continue;
            if (hurts(state) && p.getY() + 1 > body.minY) return false;
            if (opens(state)) continue;
            VoxelShape shape = state.getCollisionShape(level, p, CollisionContext.of(walker));
            if (shape.isEmpty()) continue;
            for (AABB part : shape.toAabbs()) if (part.move(p).intersects(body)) return false;
        }
        return true;
    }

    /** The height feet in the middle of a block rest at: on a slope that is not the block's highest corner. */
    private static double under(VoxelShape shape) {
        double top = Double.NEGATIVE_INFINITY;
        for (AABB part : shape.toAabbs())
            if (part.maxX > .5 - HALF && part.minX < .5 + HALF && part.maxZ > .5 - HALF && part.minZ < .5 + HALF) top = Math.max(top, part.maxY);
        return top;
    }

    /** Where feet would rest when stepping from a height into this column: up to one block up, three down. */
    private Node step(Node from, int x, int z, double tx, double tz) {
        LevelChunk here = land(x >> 4, z >> 4); if (here == null) return null;
        double cx = x + .5, cz = z + .5; boolean door = false;
        for (int by = (int) Math.floor(from.y + 1.2); by >= (int) Math.floor(from.y) - 4; by--) {
            BlockPos p = new BlockPos(x, by, z); BlockState state = block(p);
            if (state.isAir()) continue;
            if (hurts(state)) return null;
            if (opens(state)) { door |= Math.abs(by - from.y) < 1.5; continue; }
            VoxelShape shape = state.getCollisionShape(level, p, CollisionContext.of(walker));
            boolean water = shape.isEmpty() && state.getFluidState().is(FluidTags.WATER);
            if (shape.isEmpty() && !water) continue;
            double top = water ? by + .4 : by + under(shape), rise = top - from.y;
            if (top == Double.NEGATIVE_INFINITY) continue;                    // nothing of this block is under the feet
            if (rise > 1.2) continue;
            if (rise < -3.2 && !water) return null;
            if (!clear(cx, cz, top, Math.max(top, from.y) + TALL)) { if (water) return null; continue; }
            if (rise > .6 && !clear(from.x + .5, from.z + .5, from.y + TALL - .1, top + TALL)) return null;   // head room to jump
            double far = Math.hypot(x - from.x, z - from.z);
            // a cave is a way too, but open land comes first
            boolean roof = here.getHeight(Heightmap.Types.MOTION_BLOCKING, x & 15, z & 15) > top + 4;
            double cost = from.cost + far * (water ? 3 : roof ? 1.5 : 1) + (hard.contains(BlockPos.asLong(x, (int) Math.floor(top), z)) ? 40 : 0) + Math.abs(rise) * .5 + (rise < -1.2 ? 6 : 0) + (door ? 3 : 0);
            return new Node(x, z, top, water, door, from, cost, Math.hypot(cx - tx, cz - tz));
        }
        return null;
    }

    private static long key(Node n) { return BlockPos.asLong(n.x, (int) Math.floor(n.y * 2), n.z); }

    /** Way to within `near` of the goal; without a goal in sight, to the edge of the land it knows that lies best. */
    private Map<String, Object> way(Minecraft game, String id, double tx, double ty, double tz, double near, String[] held) {
        level = game.level; walker = game.player; lastKey = Long.MIN_VALUE; last = null;
        if (known != level) { known = level; land.clear(); }
        hard.clear(); for (String place : held) { String[] n = place.split(","); hard.add(BlockPos.asLong(Integer.parseInt(n[0]), Integer.parseInt(n[1]), Integer.parseInt(n[2]))); }
        long begun = System.nanoTime();
        int sx = (int) Math.floor(walker.getX()), sz = (int) Math.floor(walker.getZ());
        Node start = new Node(sx, sz, walker.getY(), walker.isInWater(), false, null, 0, Math.hypot(walker.getX() - tx, walker.getZ() - tz));
        PriorityQueue<Node> open = new PriorityQueue<>((a, b) -> Double.compare(a.cost + a.guess, b.cost + b.guess));
        Map<Long, Double> best = new HashMap<>(); Set<Long> done = new HashSet<>();
        open.add(start); best.put(key(start), 0.0);
        Node goal = null, edge = null, nearest = start; int looked = 0;
        while (!open.isEmpty() && looked < 150000) {
            Node n = open.poll();
            if (!done.add(key(n))) continue;
            looked++;
            if (n.guess <= near && (ty < -900 || Math.abs(n.y - ty) <= 2.5)) { goal = n; break; }
            if (n.guess < nearest.guess) nearest = n;
            Node[] sides = new Node[4]; int[][] four = {{1, 0}, {0, 1}, {-1, 0}, {0, -1}}; boolean border = false;
            for (int i = 0; i < 4; i++) {
                int x = n.x + four[i][0], z = n.z + four[i][1];
                border |= land(x >> 4, z >> 4) == null;
                sides[i] = step(n, x, z, tx, tz);
            }
            if (border) { edge = n; break; }                                // the first one met lies best
            List<Node> next = new ArrayList<>();
            for (int i = 0; i < 4; i++) {
                if (sides[i] != null) next.add(sides[i]);
                Node a = sides[i], b = sides[(i + 1) % 4];
                // a corner is only cut over open, level ground
                if (a == null || b == null || a.door || b.door || Math.abs(a.y - n.y) > .6 || Math.abs(b.y - n.y) > .6) continue;
                Node c = step(n, n.x + four[i][0] + four[(i + 1) % 4][0], n.z + four[i][1] + four[(i + 1) % 4][1], tx, tz);
                if (c != null && !c.door && Math.abs(c.y - n.y) <= .6) next.add(c);
            }
            for (Node m : next) {
                Double old = best.get(key(m));
                if (old == null || m.cost < old) { best.put(key(m), m.cost); open.add(m); }
            }
        }
        Node end = goal != null ? goal : edge != null ? edge : nearest;
        List<Object> points = new ArrayList<>();
        for (Node n = end; n != null; n = n.from) points.add(0, new Object[] {n.x + .5, n.y, n.z + .5, n.water, n.door});
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("id", id); out.put("end", goal != null ? "goal" : edge != null ? "edge" : "nearest"); out.put("looked", looked); out.put("land", land.size());
        out.put("ms", (System.nanoTime() - begun) / 1_000_000); out.put("points", points);
        List<String> around = new ArrayList<>(List.of("feet at " + walker.getY()));
        int by = (int) Math.floor(walker.getY());
        for (int[] d : new int[][] {{0, 0}, {1, 0}, {0, 1}, {-1, 0}, {0, -1}}) {
            StringBuilder column = new StringBuilder(d[0] + "," + d[1] + (d[0] == 0 && d[1] == 0 ? "" : step(start, sx + d[0], sz + d[1], tx, tz) == null ? " shut" : " open"));
            for (int y = by + 2; y >= by - 1; y--) {
                BlockPos p = new BlockPos(sx + d[0], y, sz + d[1]); BlockState state = block(p);
                VoxelShape shape = state.getCollisionShape(level, p, CollisionContext.of(walker));
                column.append(" | ").append(net.minecraft.core.registries.BuiltInRegistries.BLOCK.getKey(state.getBlock())).append(shape.isEmpty() ? "" : " " + shape.bounds());
            }
            around.add(column.toString());
        }
        out.put("around", around);
        return out;
    }
}
