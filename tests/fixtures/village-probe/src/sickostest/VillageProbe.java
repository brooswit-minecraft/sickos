package sickostest;

import etcodehome.freeterraforged.world.worldgen.FTFRandomState;
import etcodehome.freeterraforged.world.worldgen.densityfunction.tile.TileCache;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.TreeMap;
import net.minecraft.core.Holder;
import net.minecraft.core.QuartPos;
import net.minecraft.core.registries.Registries;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.ChunkPos;
import net.minecraft.world.level.biome.Biome;
import net.minecraft.world.level.chunk.ChunkGenerator;
import net.minecraft.world.level.levelgen.RandomState;
import net.minecraft.world.level.levelgen.structure.BuiltinStructureSets;
import net.minecraft.world.level.levelgen.structure.Structure;
import net.minecraft.world.level.levelgen.structure.StructureSet;
import net.minecraft.world.level.levelgen.structure.placement.RandomSpreadStructurePlacement;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.server.ServerStartedEvent;

/**
 * Test only: what it costs to ask the game's own rule for a village start (Structure.findValidGenerationPoint) from one
 * background thread in the full pack, place by place, and what a look at the biomes alone could spare. It loads no chunk
 * for its answers.
 */
@Mod("sickostestvillages")
public final class VillageProbe {
    private static final int STEP = 8;
    private static final int[] REACHES = {48, 64};
    private MinecraftServer server;
    private ServerLevel level;
    private ChunkGenerator generator;
    private RandomState random;
    private TileCache tiles;
    private RandomSpreadStructurePlacement placement;
    private List<Holder<Structure>> villages;
    private final Map<String, Integer> misses = new TreeMap<>();

    private record Answer(boolean present, long millis, int height) {}

    public VillageProbe() {
        NeoForge.EVENT_BUS.addListener(this::started);
    }

    private void started(ServerStartedEvent event) {
        server = event.getServer();
        level = server.overworld();
        generator = level.getChunkSource().getGenerator();
        random = level.getChunkSource().randomState();
        tiles = ((FTFRandomState) (Object) random).generatorContext().cache;
        StructureSet set = level.registryAccess().registryOrThrow(Registries.STRUCTURE_SET)
                .getHolderOrThrow(BuiltinStructureSets.VILLAGES).value();
        villages = set.structures().stream().map(StructureSet.StructureSelectionEntry::structure).toList();
        placement = (RandomSpreadStructurePlacement) level.getChunkSource().getGeneratorState()
                .getPlacementsForStructure(villages.get(0)).get(0);
        Thread worker = new Thread(this::work, "village probe");
        worker.setDaemon(true);
        worker.setPriority(Thread.NORM_PRIORITY - 1);
        worker.start();
    }

    private void work() {
        try {
            say("processors " + Runtime.getRuntime().availableProcessors() + ", spacing " + placement.spacing() + ", villages "
                    + villages.stream().map(Holder::getRegisteredName).toList());
            Thread.sleep(20_000);
            // Areas far apart, so that each starts with none of its terrain worked out.
            today("quiet", places(0, 0, 2));
            biomesFirst("quiet", places(40, 0, 3));
            load(true);
            Thread.sleep(5_000);
            today("busy", places(0, 40, 2));
            biomesFirst("busy", places(40, 40, 3));
            say("biome check against the real rule, villages it would have missed: " + misses);
            say("DONE");
        } catch (Throwable error) {
            error.printStackTrace();
            say("FAILED " + error);
        }
    }

    /** The places around a region where a village may stand, nearest ring first, without the middle. */
    private List<ChunkPos> places(int regionX, int regionZ, int rings) {
        List<ChunkPos> found = new ArrayList<>();
        for (int ring = 1; ring <= rings; ring++) {
            for (int x = -ring; x <= ring; x++) {
                for (int z = -ring; z <= ring; z++) {
                    if (Math.max(Math.abs(x), Math.abs(z)) == ring) {
                        found.add(placement.getPotentialStructureChunk(level.getSeed(),
                                (regionX + x) * placement.spacing(), (regionZ + z) * placement.spacing()));
                    }
                }
            }
        }
        return found;
    }

    /** As boards ask today: every kind of village in turn until one fits. */
    private void today(String when, List<ChunkPos> places) throws Exception {
        long all = System.nanoTime();
        int index = 0, standing = 0;
        long firstTen = -1;
        for (ChunkPos chunk : places) {
            StringBuilder line = new StringBuilder();
            long start = System.nanoTime();
            boolean present = false;
            for (Holder<Structure> village : villages) {
                Answer answer = watched(village.value(), chunk);
                line.append(' ').append(name(village)).append('=').append(answer.present ? "yes" : "no").append('/').append(answer.millis);
                if (answer.present) {
                    present = true;
                    break;
                }
            }
            standing += present ? 1 : 0;
            index++;
            if (firstTen < 0 && since(all) > 10_000) {
                firstTen = index;
            }
            say("today " + when + " place " + index + " " + since(start) + " ms " + (present ? "VILLAGE" : "none") + line);
        }
        say("TODAY " + when + ": " + places.size() + " places in " + since(all) + " ms, " + standing + " with a village; after 10 s it was at place "
                + (firstTen < 0 ? "the end" : firstTen));
    }

    /** Biomes first, which works no terrain tile out; then the real rule, for the kinds that may stand there and, to check, for the others. */
    private void biomesFirst(String when, List<ChunkPos> places) throws Exception {
        long biomes = 0, rule = 0, spared = 0;
        int index = 0, standing = 0, asked = 0, ruledOut = 0;
        for (ChunkPos chunk : places) {
            index++;
            boolean cold = missing(chunk);
            Map<String, Set<Holder<Biome>>> seen = new HashMap<>();
            long[] cost = new long[REACHES.length];
            for (int i = REACHES.length - 1; i >= 0; i--) {
                long start = System.nanoTime();
                seen.put("r" + REACHES[i] + "top", around(chunk, REACHES[i], level.getMaxBuildHeight() - 1));
                cost[i] = since(start);
            }
            boolean stillCold = missing(chunk);
            long widest = cost[REACHES.length - 1];
            biomes += widest;
            seen.put("r64y64", around(chunk, 64, 64));
            seen.put("r64y128", around(chunk, 64, 128));
            seen.put("r64y200", around(chunk, 64, 200));
            StringBuilder line = new StringBuilder();
            boolean present = false;
            int kinds = 0;
            List<Holder<Structure>> others = new ArrayList<>();
            for (Holder<Structure> village : villages) {
                if (!fits(village, seen.get("r64top"))) {
                    others.add(village);
                    continue;
                }
                kinds++;
                Answer answer = watched(village.value(), chunk);
                rule += answer.millis;
                check(village, answer, seen);
                line.append(' ').append(name(village)).append('=').append(answer.present ? "yes" : "no").append('/').append(answer.millis);
                present |= answer.present;
            }
            asked += kinds;
            ruledOut += kinds == 0 ? 1 : 0;
            for (Holder<Structure> village : others) {
                Answer answer = watched(village.value(), chunk);
                spared += answer.millis;
                check(village, answer, seen);
                line.append(" [").append(name(village)).append('=').append(answer.present ? "YES" : "no").append('/').append(answer.millis).append(']');
                present |= answer.present;
            }
            standing += present ? 1 : 0;
            say("biomes " + when + " place " + index + " biomes " + widest + " ms, tile there before/after them " + !cold + "/" + !stillCold
                    + ", kinds left " + kinds + " " + (present ? "VILLAGE" : "none") + line);
        }
        say("BIOMES " + when + ": " + places.size() + " places, " + standing + " with a village; biomes " + biomes + " ms, places ruled out " + ruledOut
                + ", kinds asked " + asked + " in " + rule + " ms, the other kinds " + spared + " ms");
    }

    private void check(Holder<Structure> village, Answer answer, Map<String, Set<Holder<Biome>>> seen) {
        if (!answer.present) {
            return;
        }
        misses.merge("villages", 1, Integer::sum);
        seen.forEach((how, biomes) -> misses.merge(how, fits(village, biomes) ? 0 : 1, Integer::sum));
    }

    private static boolean fits(Holder<Structure> village, Set<Holder<Biome>> biomes) {
        return biomes.stream().anyMatch(village.value().biomes()::contains);
    }

    private Set<Holder<Biome>> around(ChunkPos chunk, int reach, int y) {
        Set<Holder<Biome>> found = new HashSet<>();
        for (int x = -reach; x <= reach; x += STEP) {
            for (int z = -reach; z <= reach; z += STEP) {
                found.add(generator.getBiomeSource().getNoiseBiome(QuartPos.fromBlock(chunk.getMinBlockX() + x), QuartPos.fromBlock(y),
                        QuartPos.fromBlock(chunk.getMinBlockZ() + z), random.sampler()));
            }
        }
        return found;
    }

    /** Whether the terrain mod has not worked out the tile this place is in. */
    private boolean missing(ChunkPos chunk) {
        return tiles.provideIfPresent(tiles.chunkToTile(chunk.x), tiles.chunkToTile(chunk.z)) == null;
    }

    /** The game's own rule; whoever takes long is looked at from outside. */
    private Answer watched(Structure village, ChunkPos chunk) throws Exception {
        Thread self = Thread.currentThread();
        Map<String, Integer> where = new TreeMap<>();
        Thread watcher = new Thread(() -> {
            try {
                Thread.sleep(500);
                while (true) {
                    String at = self.getState() + " " + place(self.getStackTrace());
                    synchronized (where) {
                        where.merge(at, 1, Integer::sum);
                    }
                    Thread.sleep(50);
                }
            } catch (InterruptedException over) {
                // The rule has answered.
            }
        }, "village probe watcher");
        watcher.setDaemon(true);
        watcher.start();
        long start = System.nanoTime();
        Optional<Structure.GenerationStub> point = village.findValidGenerationPoint(new Structure.GenerationContext(level.registryAccess(),
                generator, generator.getBiomeSource(), random, level.getStructureManager(), level.getSeed(), chunk, level, village.biomes()::contains));
        long millis = since(start);
        watcher.interrupt();
        watcher.join();
        if (millis > 1500) {
            say("slow " + millis + " ms, seen after 0.5 s: " + where);
        }
        return new Answer(point.isPresent(), millis, point.map(stub -> stub.position().getY()).orElse(0));
    }

    private static String place(StackTraceElement[] stack) {
        StringBuilder line = new StringBuilder();
        for (StackTraceElement frame : stack) {
            String owner = frame.getClassName();
            if (owner.contains("freeterraforged") || frame.getMethodName().contains("ftf$")) {
                line.append(owner.substring(owner.lastIndexOf('.') + 1)).append('.').append(frame.getMethodName()).append(':').append(frame.getLineNumber()).append('<');
            }
        }
        return line.isEmpty() ? "elsewhere" : line.toString();
    }

    /** Land that is being generated elsewhere at the same time, as when people walk about. */
    private void load(boolean on) {
        server.execute(() -> {
            for (int x = 0; x < 32; x++) {
                for (int z = 0; z < 32; z++) {
                    level.setChunkForced(-3000 + x, -3000 + z, on);
                }
            }
        });
    }

    private static long since(long start) {
        return (System.nanoTime() - start) / 1_000_000;
    }

    private static String name(Holder<Structure> village) {
        String name = village.getRegisteredName();
        return name.substring(name.indexOf(':') + 1);
    }

    private static void say(String text) {
        System.out.println("SICKOS PROBE " + text);
    }
}
