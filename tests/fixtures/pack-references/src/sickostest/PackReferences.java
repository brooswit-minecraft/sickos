package sickostest;

import com.mojang.authlib.GameProfile;
import com.mojang.brigadier.arguments.StringArgumentType;
import java.io.PrintWriter;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.UUID;
import net.minecraft.commands.Commands;
import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.Tag;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.GameType;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.Vec3;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.common.util.FakePlayer;
import net.neoforged.neoforge.common.util.FakePlayerFactory;
import net.neoforged.neoforge.event.RegisterCommandsEvent;

/** Test only: lists every registered name, uses an item on the ground, and says what stands where. */
@Mod("sickostestreferences")
public final class PackReferences {
    public PackReferences() {
        NeoForge.EVENT_BUS.addListener(PackReferences::commands);
    }

    private static void commands(RegisterCommandsEvent event) {
        event.getDispatcher().register(Commands.literal("refs")
                .then(Commands.literal("dump").executes(c -> say("dump", () -> dump(c.getSource().getServer()))))
                .then(Commands.literal("entities").executes(c -> say("entities", () -> entities(c.getSource().getServer().overworld()))))
                .then(Commands.literal("graft").then(Commands.argument("words", StringArgumentType.greedyString()).executes(c -> say("graft",
                        () -> graft(c.getSource().getServer().overworld(), StringArgumentType.getString(c, "words").split(" "))))))
                .then(Commands.literal("block").then(Commands.argument("words", StringArgumentType.greedyString()).executes(c -> say("block",
                        () -> block(c.getSource().getServer().overworld(), StringArgumentType.getString(c, "words").split(" "))))))
                .then(Commands.literal("use").then(Commands.argument("words", StringArgumentType.greedyString()).executes(c -> say("use",
                        () -> use(c.getSource().getServer().overworld(), StringArgumentType.getString(c, "words").split(" ")))))));
    }

    private interface Job { String run() throws Exception; }

    private static int say(String what, Job job) {
        String answer;
        try {
            answer = job.run();
        } catch (Throwable error) {
            error.printStackTrace();
            answer = "FAILED " + error;
        }
        System.out.println("REFS " + what + " " + answer);
        return 1;
    }

    private static String dump(MinecraftServer server) throws Exception {
        int lines = 0;
        try (PrintWriter out = new PrintWriter(Files.newBufferedWriter(Path.of("refs.txt")))) {
            for (var registry : (Iterable<net.minecraft.core.RegistryAccess.RegistryEntry<?>>) server.registryAccess().registries()::iterator) {
                for (ResourceLocation id : registry.value().keySet()) {
                    out.println(registry.key().location() + " " + id);
                    lines++;
                }
                registry.value().getTags().forEach(pair -> pair.getSecond().forEach(holder -> out.println(
                        "tag:" + pair.getFirst().location() + " " + holder.unwrapKey().map(key -> key.location().toString()).orElse("?"))));
            }
            for (var recipe : server.getRecipeManager().getRecipes()) {
                out.println("recipe " + recipe.id());
                try {
                out.println("recipe-result:" + recipe.id() + " " + BuiltInRegistries.ITEM.getKey(recipe.value().getResultItem(server.registryAccess()).getItem()));
                for (var ingredient : recipe.value().getIngredients()) {
                    for (ItemStack stack : ingredient.getItems()) {
                        out.println("recipe-ingredient:" + recipe.id() + " " + BuiltInRegistries.ITEM.getKey(stack.getItem()));
                    }
                }
                } catch (RuntimeException odd) {
                    out.println("recipe-unread:" + recipe.id() + " " + odd.getClass().getSimpleName());
                }
            }
        }
        return lines + " names";
    }

    private static String use(ServerLevel level, String[] words) {
        BlockPos ground = new BlockPos(Integer.parseInt(words[1]), Integer.parseInt(words[2]), Integer.parseInt(words[3]));
        FakePlayer player = FakePlayerFactory.get(level, new GameProfile(UUID.fromString("5b1c0f0e-0000-4000-8000-000000000001"), "refs"));
        player.setGameMode(GameType.CREATIVE);
        player.moveTo(ground.getX() + 0.5, ground.getY() + 1, ground.getZ() - 3.5, 0, 45);
        ItemStack stack = new ItemStack(BuiltInRegistries.ITEM.get(ResourceLocation.parse(words[0])));
        player.setItemInHand(InteractionHand.MAIN_HAND, stack);
        var result = player.gameMode.useItemOn(player, level, stack, InteractionHand.MAIN_HAND,
                new BlockHitResult(new Vec3(ground.getX() + 0.5, ground.getY() + 1, ground.getZ() + 0.5), Direction.UP, ground, false));
        player.setItemInHand(InteractionHand.MAIN_HAND, ItemStack.EMPTY);
        return words[0] + " " + result;
    }

    /** A second copy of a placed vehicle, moved, with one of its parts named after another pack's part. */
    private static String graft(ServerLevel level, String[] words) {
        for (Entity entity : level.getAllEntities()) {
            CompoundTag tag = new CompoundTag();
            entity.saveWithoutId(tag);
            if (!words[0].equals(tag.getString("packID"))) {
                continue;
            }
            tag = tag.copy();
            for (String key : tag.getAllKeys().stream().sorted().toList()) {
                if (tag.get(key) instanceof CompoundTag part && part.contains("packID")) {
                    String before = part.getString("packID") + ":" + part.getString("systemName");
                    part.putString("packID", words[1]);
                    part.putString("systemName", words[2]);
                    part.putString("subName", "");
                    renew(tag);
                    Entity copy = entity.getType().create(level);
                    copy.load(tag);
                    copy.setUUID(UUID.randomUUID());
                    copy.moveTo(Integer.parseInt(words[3]) + 0.5, Integer.parseInt(words[4]), Integer.parseInt(words[5]) + 0.5);
                    return key + " " + before + " -> " + words[1] + ":" + words[2] + " added " + level.addFreshEntity(copy);
                }
            }
            return "no part in " + names(tag) + " keys " + tag.getAllKeys();
        }
        return "no vehicle of " + words[0];
    }

    private static void renew(CompoundTag tag) {
        for (String key : java.util.List.copyOf(tag.getAllKeys())) {
            if (tag.get(key) instanceof CompoundTag inner) {
                renew(inner);
            } else if (key.toLowerCase().contains("uniqueuuid")) {
                if (tag.hasUUID(key)) {
                    tag.putUUID(key, UUID.randomUUID());
                } else {
                    tag.putString(key, UUID.randomUUID().toString());
                }
            }
        }
    }

    private static String block(ServerLevel level, String[] words) {
        BlockPos at = new BlockPos(Integer.parseInt(words[0]), Integer.parseInt(words[1]), Integer.parseInt(words[2]));
        BlockEntity holder = level.getBlockEntity(at);
        return at.toShortString() + " " + level.getBlockState(at) + " " + (holder == null ? "-" : names(holder.saveWithFullMetadata(level.registryAccess())));
    }

    private static String entities(ServerLevel level) {
        StringBuilder text = new StringBuilder();
        int count = 0;
        for (Entity entity : level.getAllEntities()) {
            CompoundTag tag = entity.saveWithoutId(new CompoundTag());
            text.append("\nREFS entity ").append(BuiltInRegistries.ENTITY_TYPE.getKey(entity.getType())).append(' ')
                    .append(entity.blockPosition().toShortString()).append(' ').append(names(tag));
            count++;
        }
        return count + " in all" + text;
    }

    /** Pack and system names, in order, wherever they are in the tag. */
    private static String names(CompoundTag tag) {
        StringBuilder text = new StringBuilder();
        for (String key : tag.getAllKeys().stream().sorted().toList()) {
            Tag value = tag.get(key);
            if (value instanceof CompoundTag inner) {
                String below = names(inner);
                if (!below.isEmpty()) {
                    text.append(key).append('{').append(below).append("} ");
                }
            } else if (value.getId() == Tag.TAG_STRING && (key.toLowerCase().contains("packid") || key.toLowerCase().contains("systemname")
                    || key.toLowerCase().contains("subname") || key.equals("id") || key.equals("Items")) || key.equals("Items") || key.equals("Item")) {
                text.append(key).append('=').append(value.getAsString()).append(' ');
            }
        }
        return text.toString();
    }
}
