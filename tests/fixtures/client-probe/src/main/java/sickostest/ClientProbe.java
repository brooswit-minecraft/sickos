package sickostest;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import net.minecraft.client.Minecraft;
import net.minecraft.client.Screenshot;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.core.registries.BuiltInRegistries;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.RenderFrameEvent;
import net.neoforged.neoforge.common.NeoForge;

/** THROWAWAY: tells the test which screen the real client shows, takes pictures and quits on request. It never clicks. */
@Mod(value = "sickostestclient", dist = Dist.CLIENT)
public final class ClientProbe {
    private static final Path REQUEST = Path.of("probe-request");
    private Object shown = this;
    private int drawn;
    private final Walk walk = new Walk();

    public ClientProbe() {
        NeoForge.EVENT_BUS.addListener(this::tick);
        NeoForge.EVENT_BUS.addListener((RenderFrameEvent.Post event) -> walk.frames++);
    }

    private void tick(ClientTickEvent.Post event) {
        Minecraft game = Minecraft.getInstance();
        if (game.screen != shown) {
            shown = game.screen;
            System.out.println("SICKOS SCREEN " + describe(game));
        }
        if (game.level != null && game.player != null && game.levelRenderer.countRenderedSections() >= 5 && ++drawn == 100) {
            System.out.println("SICKOS DRAWN " + game.getUser().getName());
        }
        walk.tick(game);
        if (!Files.exists(REQUEST)) return;
        try {
            String[] words = Files.readString(REQUEST).trim().split(" ");
            Files.delete(REQUEST);
            if (words[0].equals("picture")) {
                Screenshot.grab(game.gameDirectory, words[1], game.getMainRenderTarget(),
                        message -> System.out.println("SICKOS PICTURE " + words[1]));
            } else if (words[0].equals("quit")) {
                System.out.println("SICKOS QUIT");
                game.stop();
            } else walk.request(game, words);
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }

    private static String describe(Minecraft game) {
        Map<String, Object> seen = new LinkedHashMap<>();
        seen.put("screen", game.screen == null ? "none" : game.screen.getClass().getName());
        if (game.screen != null) {
            seen.put("title", game.screen.getTitle().getString());
            seen.put("width", game.screen.width);
            seen.put("height", game.screen.height);
            seen.put("scale", game.getWindow().getGuiScale());
            if (game.screen instanceof AbstractContainerScreen<?> bag) {   // where each item lies on the screen, for a real mouse
                seen.put("slots", bag.getMenu().slots.stream().filter(slot -> slot.hasItem()).map(slot -> List.of(
                        BuiltInRegistries.ITEM.getKey(slot.getItem().getItem()).toString(),
                        bag.getGuiLeft() + slot.x + 8, bag.getGuiTop() + slot.y + 8)).toList());
            }
            if (game.screen.getClass().getSimpleName().equals("ContractsScreen")) {
                try {
                    Object menu = game.screen.getClass().getMethod("getMenu").invoke(game.screen);
                    seen.put("rows", menu.getClass().getMethod("rows").invoke(menu));
                    seen.put("boards", menu.getClass().getMethod("boards").invoke(menu));
                } catch (ReflectiveOperationException error) {
                    throw new IllegalStateException(error);
                }
            }
        }
        return new Gson().toJson(seen);
    }
}
