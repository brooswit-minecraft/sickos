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
    private static final int TICKS_WITH_TERRAIN = 400;
    private String screen = "";
    private int ticks;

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
        if (game.level == null || game.player == null || game.levelRenderer.countRenderedSections() < 20) {
            return;
        }
        if (++ticks == TICKS_WITH_TERRAIN) {
            Screenshot.grab(game.gameDirectory, "sickos-client.png", game.getMainRenderTarget(), message -> { });
        } else if (ticks == TICKS_WITH_TERRAIN + 40) {
            report(game);
            game.stop();
        }
    }

    private static void report(Minecraft game) {
        List<String> mods = ModList.get().getMods().stream().map(IModInfo::getModId).sorted().toList();
        Map<String, Object> seen = Map.of(
                "mods", mods,
                "dimension", game.level.dimension().location().toString(),
                "maxY", game.level.getMaxBuildHeight() - 1,
                "sections", game.levelRenderer.countRenderedSections(),
                "screen", game.screen == null ? "none" : game.screen.getClass().getName());
        try {
            Files.writeString(Path.of("sickos-client.json"), new Gson().toJson(seen));
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
    }
}
