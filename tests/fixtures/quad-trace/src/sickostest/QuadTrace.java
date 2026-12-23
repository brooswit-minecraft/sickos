package sickostest;

import java.io.IOException;
import java.io.PrintWriter;
import java.lang.reflect.Field;
import java.util.Locale;
import mcinterface1211.WrapperWorld;
import minecrafttransportsimulator.baseclasses.ComputedVariable;
import minecrafttransportsimulator.baseclasses.Point3D;
import minecrafttransportsimulator.entities.instances.APart;
import minecrafttransportsimulator.entities.instances.EntityVehicleF_Physics;
import minecrafttransportsimulator.entities.instances.PartEngine;
import minecrafttransportsimulator.entities.instances.PartGroundDevice;
import net.minecraft.server.MinecraftServer;
import net.neoforged.bus.api.EventPriority;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.tick.ServerTickEvent;

/** Throwaway: writes what the server's one vehicle does every tick. It only reads. */
@Mod("sickostestquadtrace")
public final class QuadTrace {
    private final long born = System.nanoTime();
    private PrintWriter out;
    private long began;
    private long before;
    private int tick;
    private int age;

    public QuadTrace() throws IOException {
        out = new PrintWriter("quad-trace.csv", "UTF-8");
        out.println("tick,ms,gapMs,workMs,vehicles,x,y,z,noseUp,rollDeg,upY,yaw,speed,throttle,brake,parked,gear,rpm,target,force,grounded,mass");
        NeoForge.EVENT_BUS.addListener(EventPriority.HIGHEST, this::before);
        NeoForge.EVENT_BUS.addListener(EventPriority.LOWEST, this::after);
    }

    private void before(ServerTickEvent.Pre event) {
        before = began;
        began = System.nanoTime();
    }

    private void after(ServerTickEvent.Post event) {
        MinecraftServer server = event.getServer();
        double work = (System.nanoTime() - began) / 1e6;
        double gap = before == 0 ? 0 : (began - before) / 1e6;
        tick++;
        int count = 0;
        EntityVehicleF_Physics car = null;
        for (EntityVehicleF_Physics found : WrapperWorld.getWrapperFor(server.overworld()).getEntitiesOfType(EntityVehicleF_Physics.class)) {
            count++;
            car = found;
        }
        if (car == null) {
            return;
        }
        if (++age == 100) {
            describe(car);
        }
        PartEngine engine = car.engines.isEmpty() ? null : car.engines.get(0);
        var o = car.orientation;
        out.println(String.format(Locale.ROOT, "%d,%d,%.1f,%.1f,%d,%.4f,%.4f,%.4f,%.2f,%.2f,%.4f,%.1f,%.4f,%.2f,%.2f,%s,%.0f,%.0f,%.0f,%.3f,%d,%.1f",
                tick, (began - born) / 1000000, gap, work, count, car.position.x, car.position.y, car.position.z,
                Math.toDegrees(Math.asin(Math.max(-1, Math.min(1, o.m12)))), Math.toDegrees(Math.atan2(o.m10, o.m11)), o.m11,
                Math.toDegrees(Math.atan2(o.m02, o.m22)), car.axialVelocity, car.throttleVar.currentValue, car.brakeVar.currentValue,
                car.parkingBrakeVar.isActive, engine == null ? 0 : engine.currentGearVar.currentValue, engine == null ? 0 : engine.rpm,
                number(engine, "engineTargetRPM"), number(engine, "engineForceValue"),
                car.groundDeviceCollective.groundedGroundDevices.size(), car.currentMass));
        out.flush();
    }

    private static double number(Object from, String name) {
        try {
            Field field = from.getClass().getDeclaredField(name);
            field.setAccessible(true);
            return ((Number) field.get(from)).doubleValue();
        } catch (ReflectiveOperationException | RuntimeException error) {
            return Double.NaN;
        }
    }

    /** The live numbers that decide the forces, once. */
    private static void describe(EntityVehicleF_Physics car) {
        say("vehicle " + car.definition.packID + ":" + car.definition.systemName + " mass " + car.getMass() + variables(car, car.getClass()));
        for (APart part : car.allParts) {
            Point3D at = part.localOffset;
            String more = part instanceof PartGroundDevice || part instanceof PartEngine ? variables(part, part.getClass()) : "";
            if (part instanceof PartGroundDevice wheel) {
                more += " height=" + wheel.getHeight() + " width=" + wheel.getWidth() + " driven=" + wheel.placementDefinition.isController;
            }
            if (part instanceof PartEngine engine) {
                more += " gearRatios=" + engine.definition.engine.gearRatios;
            }
            say("part " + part.getClass().getSimpleName() + " " + part.definition.systemName + " mass " + part.getMass() + " at " + at.x + " " + at.y + " " + at.z + more);
        }
    }

    private static String variables(Object from, Class<?> type) {
        StringBuilder text = new StringBuilder();
        for (; type != null && type != Object.class; type = type.getSuperclass()) {
            for (Field field : type.getDeclaredFields()) {
                try {
                    if (field.getType() == ComputedVariable.class) {
                        field.setAccessible(true);
                        ComputedVariable value = (ComputedVariable) field.get(from);
                        if (value != null && value.currentValue != 0) {
                            text.append(String.format(Locale.ROOT, " %s=%.4f", field.getName(), value.currentValue));
                        }
                    }
                } catch (ReflectiveOperationException | RuntimeException error) {
                    text.append(" ").append(field.getName()).append("=?");
                }
            }
        }
        return text.toString();
    }

    private static void say(String text) {
        System.out.println("QUAD " + text);
    }
}
