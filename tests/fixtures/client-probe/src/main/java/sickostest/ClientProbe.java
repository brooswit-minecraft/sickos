package sickostest;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import net.minecraft.client.Minecraft;
import net.minecraft.client.Screenshot;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.fml.ModList;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforgespi.language.IModInfo;

/** Reports what a real client sees after it joins the throwaway server, then quits. */
@Mod(value = "sickostestclient", dist = Dist.CLIENT)
public final class ClientProbe {
    private static final int TICKS_WITH_TERRAIN = 700;
    private String screen = "";
    private int ticks;
    private int openTicks;
    private int closed;
    private boolean reported;
    private static int drops;

    public ClientProbe() {
        NeoForge.EVENT_BUS.addListener(this::tick);
    }

    private void tick(ClientTickEvent.Post event) {
        Minecraft game = Minecraft.getInstance();
        String now = game.screen == null ? "none" : game.screen.getClass().getName() + " \"" + game.screen.getTitle().getString() + "\"";
        if (!now.equals(screen)) {
            screen = now;
            System.out.println("SICKOS SCREEN " + now);
        }
        // TEMPORARY: close a mod's own screen after two seconds, as a player would, and time how fast it returns.
        if (game.screen != null && game.player != null && game.screen.getClass().getName().startsWith("mcinterface")) {
            if (++openTicks == 1) {
                System.out.println("SICKOS POPUP opened at player tick " + game.player.tickCount);
            } else if (openTicks == 40 && closed < 3) {
                closed++;
                game.setScreen(null);
                System.out.println("SICKOS POPUP closed at player tick " + game.player.tickCount);
                openTicks = 0;
            }
        } else {
            openTicks = 0;
        }
        if (reported) {
            return;
        }
        if (game.level == null || game.player == null || game.levelRenderer.countRenderedSections() < 20) {
            return;
        }
        int now2 = 0;
        for (var entity : game.level.entitiesForRendering()) {
            if (net.minecraft.world.entity.EntityType.getKey(entity.getType()).toString().equals("dynamicatmosphere:falling_condensation")) now2++;
        }
        drops = Math.max(drops, now2);
        if (++ticks == TICKS_WITH_TERRAIN) {
            Screenshot.grab(game.gameDirectory, "sickos-client.png", game.getMainRenderTarget(), message -> { });
        } else if (ticks == TICKS_WITH_TERRAIN + 40) {
            report(game);
            System.out.println("SICKOS REPORT written");
            reported = true;
            game.stop();
        }
    }

    private static void report(Minecraft game) {
        List<String> mods = ModList.get().getMods().stream().map(IModInfo::getModId).sorted().toList();
        Map<String, Object> seen = Map.of(
                "mods", mods,
                "dimension", game.level.dimension().location().toString(),
                "maxY", game.level.getMaxBuildHeight() - 1,
                "drops", drops,
                "sections", game.levelRenderer.countRenderedSections(),
                "screen", game.screen == null ? "none" : game.screen.getClass().getName());
        try {
            Files.writeString(Path.of("sickos-client.json"), new Gson().toJson(seen));
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }
}
