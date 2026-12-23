package sickostest;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import mcinterface1211.WrapperPlayer;
import mcinterface1211.WrapperWorld;
import minecrafttransportsimulator.entities.instances.EntityVehicleF_Physics;
import minecrafttransportsimulator.entities.instances.PartEngine;
import minecrafttransportsimulator.entities.instances.PartSeat;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.Screenshot;
import net.minecraft.client.multiplayer.ClientLevel;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.commands.arguments.EntityAnchorArgument;
import net.minecraft.core.BlockPos;
import net.minecraft.world.level.levelgen.Heightmap;
import net.minecraft.world.phys.Vec3;

/**
 * TEMPORARY, side branch only. Places one vehicle with the use key, sits in it with the use key and
 * logs how it moves while the script outside the game holds the real W key. It never moves the
 * vehicle and never calls Immersive Vehicles' controls.
 */
final class DriveProbe {
    private static final int LENGTH = 28;
    private int stage;
    private int age;
    private BlockPos start;
    private int dx;
    private int dz;
    private Vec3 stand;
    private EntityVehicleF_Physics vehicle;
    private Vec3 from;
    private double top;
    private final Map<String, Object> seen = new LinkedHashMap<>();

    /** Returns true once there is nothing left to do. */
    boolean tick(Minecraft game) {
        LocalPlayer player = game.player;
        ClientLevel level = game.level;
        age++;
        if (age == 900) {
            Screenshot.grab(game.gameDirectory, "sickos-drive.png", game.getMainRenderTarget(), message -> { });
        }
        if (age >= 900) {
            return age > 940 && end("gave up in stage " + stage);
        }
        switch (stage) {
            case 0 -> {
                if (System.getenv("QUAD_ROUTE") == null) {
                    findRoute(level, player.blockPosition());
                } else { // Throwaway: the same spot in every run, "x y z dx dz".
                    String[] route = System.getenv("QUAD_ROUTE").split(" ");
                    start = new BlockPos(Integer.parseInt(route[0]), Integer.parseInt(route[1]), Integer.parseInt(route[2]));
                    dx = Integer.parseInt(route[3]);
                    dz = Integer.parseInt(route[4]);
                    stand = new Vec3(start.getX() + 2 * dz + 0.5, start.getY(), start.getZ() - 2 * dx + 0.5);
                }
                if (start == null) {
                    return end("no dry route near spawn");
                }
                double yaw = Math.toDegrees(Math.atan2(-dx, dz)) + 90;
                say(String.format(Locale.ROOT, "SPOT %.2f %.2f %.2f %.0f", stand.x, stand.y, stand.z, yaw));
                next();
            }
            case 1 -> { // The script teleports the player there and hands over the vehicle.
                int slot = 0; // New players already hold Immersive Vehicles' manuals.
                while (slot < 9 && !player.getInventory().getItem(slot).getItem().toString().contains("quad")) {
                    slot++;
                }
                boolean there = player.isCreative() && player.position().distanceTo(stand) < 1.5 && player.onGround() && slot < 9;
                if (there && game.levelRenderer.countRenderedSections() >= (System.getenv("QUAD_ROUTE") == null ? 20 : 4) && age > 100) {
                    player.getInventory().selected = slot;
                    look(player, start.getX() + 0.5, start.getY(), start.getZ() + 0.5);
                    next();
                }
            }
            case 2 -> {
                look(player, start.getX() + 0.5, start.getY(), start.getZ() + 0.5);
                if (age % 100 == 20) {
                    say("placing " + player.getMainHandItem() + " at " + game.hitResult.getLocation());
                    // One press only: a creative player keeps the item, so holding the key places another one.
                    KeyMapping.click(game.options.keyUse.getKey());
                }
                for (EntityVehicleF_Physics found : WrapperWorld.getWrapperFor(level).getEntitiesOfType(EntityVehicleF_Physics.class)) {
                    vehicle = found;
                }
                if (vehicle != null) {
                    say("vehicle " + vehicle.definition.packID + ":" + vehicle.definition.systemName);
                    player.getInventory().selected = 8;
                    next();
                }
            }
            case 3 -> {
                if (age % 10 == 0) {
                    say("before sitting: " + state());
                }
                if (WrapperPlayer.getWrapperFor(player).getEntityRiding() instanceof PartSeat seat) {
                    game.options.keyUse.setDown(false);
                    int here = vehicles();
                    if (here != 1 || seat.vehicleOn != vehicle) {
                        return end(here + " vehicles in the world, sitting in the watched one: " + (seat.vehicleOn == vehicle));
                    }
                    say("sitting, driver seat " + seat.placementDefinition.isController + ", parts " + vehicle.allParts.size());
                    seen.put("vehicle", vehicle.definition.packID + ":" + vehicle.definition.systemName);
                    seen.put("parts", vehicle.allParts.size());
                    seen.put("driverSeat", seat.placementDefinition.isController);
                    next();
                } else if (age > 60) {
                    vehicle.allParts.stream().filter(part -> part instanceof PartSeat).findFirst().ifPresent(part ->
                            look(player, part.position.x, part.position.y + new double[] {0, 0.3, -0.3, 0.6}[age / 40 % 4], part.position.z));
                    game.options.keyUse.setDown(age % 40 > 20 && age % 40 < 24);
                    if (age % 40 == 0) {
                        say("not sitting yet, vehicle at " + place() + ", parts " + vehicle.allParts.size());
                    }
                }
            }
            case 4 -> {
                boolean running = !vehicle.engines.isEmpty() && vehicle.engines.stream().allMatch(engine -> engine.running);
                if (running && age > 60) {
                    from = place();
                    say("READY engine running after " + age + " ticks at " + from);
                    next();
                } else if (age % 10 == 0) {
                    say("waiting for the engine: " + state());
                }
            }
            default -> {
                double away = place().subtract(from).horizontalDistance();
                top = Math.max(top, Math.abs(vehicle.axialVelocity));
                if (age % 10 == 0) {
                    say(String.format(Locale.ROOT, "t=%d moved=%.2f %s", age, away, state()));
                }
                if (age == 70) {
                    Screenshot.grab(game.gameDirectory, "sickos-drive.png", game.getMainRenderTarget(), message -> { });
                }
                if (age == 300) {
                    seen.put("moved", away);
                    seen.put("topSpeedBlocksPerTick", top);
                    seen.put("atRest", Math.abs(vehicle.axialVelocity) < 0.02);
                    return end("drove");
                }
            }
        }
        return false;
    }

    private void next() {
        stage++;
        age = 0;
    }

    private static int vehicles() {
        int count = 0;
        for (EntityVehicleF_Physics found : WrapperWorld.getWrapperFor(Minecraft.getInstance().level).getEntitiesOfType(EntityVehicleF_Physics.class)) {
            count++;
        }
        return count;
    }

    private Vec3 place() {
        return new Vec3(vehicle.position.x, vehicle.position.y, vehicle.position.z);
    }

    private String state() {
        StringBuilder text = new StringBuilder(String.format(Locale.ROOT, "vehicles=%d player creative=%s speed=%.3f x=%.2f y=%.2f z=%.2f angles=%.0f,%.0f,%.0f battery=%.1f parked=%s throttle=%.2f brake=%.2f fuel=%.1f creative=%s",
                vehicles(), Minecraft.getInstance().player.isCreative(), vehicle.axialVelocity, vehicle.position.x, vehicle.position.y, vehicle.position.z,
                vehicle.orientation.angles.x, vehicle.orientation.angles.y, vehicle.orientation.angles.z, vehicle.electricPower, vehicle.parkingBrakeVar.isActive, vehicle.throttleVar.currentValue, vehicle.brakeVar.currentValue,
                vehicle.fuelTank.getFluidLevel(), vehicle.isCreative));
        for (PartEngine engine : vehicle.engines) {
            text.append(String.format(Locale.ROOT, " engine[%s rpm=%.0f magneto=%s starter=%s gear=%.0f]", engine.running ? "running" : "off", engine.rpm, engine.magnetoVar.isActive, engine.electricStarterVar.isActive, engine.currentGearVar.currentValue));
        }
        return text.toString();
    }

    private static void look(LocalPlayer player, double x, double y, double z) {
        player.lookAt(EntityAnchorArgument.Anchor.EYES, new Vec3(x, y, z));
    }

    private boolean end(String how) {
        seen.put("end", how);
        say("END " + seen);
        try {
            Files.writeString(Path.of("sickos-drive.json"), new Gson().toJson(seen));
        } catch (IOException error) {
            throw new IllegalStateException(error);
        }
        return true;
    }

    private static void say(String text) {
        System.out.println("SICKOS DRIVE " + text);
    }

    private static int height(ClientLevel level, int x, int z) {
        return level.getHeight(Heightmap.Types.MOTION_BLOCKING, x, z);
    }

    /** The smoothest dry natural strip near the player; nothing is built or cleared for it. */
    private void findRoute(ClientLevel level, BlockPos near) {
        int best = Integer.MAX_VALUE;
        for (int x = near.getX() - 40; x <= near.getX() + 40; x += 2) {
            for (int z = near.getZ() - 40; z <= near.getZ() + 40; z += 2) {
                for (int[] way : new int[][] {{1, 0}, {-1, 0}, {0, 1}, {0, -1}}) {
                    int cost = cost(level, x, z, way[0], way[1], best);
                    if (cost < best) {
                        best = cost;
                        dx = way[0];
                        dz = way[1];
                        start = new BlockPos(x, height(level, x, z), z);
                    }
                }
            }
        }
        if (start != null) {
            // An Immersive Vehicles car is placed facing the player's left, so stand on its right side.
            int sx = start.getX() + 2 * dz;
            int sz = start.getZ() - 2 * dx;
            stand = new Vec3(sx + 0.5, height(level, sx, sz), sz + 0.5);
            say("route from " + start + " towards " + dx + "," + dz + ", unevenness " + best);
        }
    }

    private static int cost(ClientLevel level, int x, int z, int dx, int dz, int best) {
        int cost = 0;
        for (int along = -3; along < LENGTH; along++) {
            for (int side = -3; side <= 3; side++) {
                int px = x + along * dx - side * dz;
                int pz = z + along * dz + side * dx;
                if (!level.hasChunk(px >> 4, pz >> 4)) {
                    return Integer.MAX_VALUE;
                }
                int here = height(level, px, pz);
                if (!level.getFluidState(new BlockPos(px, here - 1, pz)).isEmpty()) {
                    return Integer.MAX_VALUE;
                }
                // Nothing may stand between the player and the spot the vehicle goes to.
                if (along == 0 && side <= 0 && !level.getBlockState(new BlockPos(px, here, pz)).isAir()) {
                    return Integer.MAX_VALUE;
                }
                int step = Math.abs(here - height(level, px + dx, pz + dz));
                cost += step * step * step;
                if (cost >= best) {
                    return Integer.MAX_VALUE;
                }
            }
        }
        return cost;
    }
}
