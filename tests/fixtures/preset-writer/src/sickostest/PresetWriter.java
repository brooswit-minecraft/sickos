package sickostest;

import etcodehome.freeterraforged.data.worldgen.Datapacks;
import etcodehome.freeterraforged.data.worldgen.preset.settings.Presets;
import java.nio.file.Files;
import java.nio.file.Path;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.server.ServerStartedEvent;

/** Writes FreeTerraForged's default preset the way its Customize screen does. */
@Mod("sickostestpreset")
public final class PresetWriter {
    public PresetWriter() {
        NeoForge.EVENT_BUS.addListener(PresetWriter::write);
    }

    private static void write(ServerStartedEvent event) {
        try {
            Path work = Files.createDirectories(Path.of("preset-work"));
            Datapacks.makePreset(Presets.makeFTFDefault(), event.getServer().registryAccess(),
                    work, work.resolve("output"), "Default").run();
            System.out.println("SICKOS PRESET WRITTEN");
        } catch (Exception error) {
            error.printStackTrace();
            System.out.println("SICKOS PRESET FAILED");
        }
    }
}
