// No Swing entry point. Run only file-oriented methods selected by the local adapter.
import java.net.URLClassLoader;
import java.nio.file.Path;
import java.io.File;
import java.lang.reflect.*;
import java.util.*;

class PluginHost {
    private static void table(String operation, String input, String output) throws Exception {
        Map<String,Object> args = new HashMap<>();
        args.put("inputPath", input);
        args.put("outputPath", output);
        Class<?> cls = Class.forName("biocjava.rpc.handler.TableToolsHandler");
        Object result = cls.getMethod("handle", String.class, Map.class)
            .invoke(cls.getConstructor().newInstance(), operation, args);
        if (!(result instanceof Map) || !Boolean.TRUE.equals(((Map<?,?>) result).get("ok")))
            throw new IllegalStateException(String.valueOf(result));
    }

    private static void plugin(String[] args) throws Exception {
        File root = new File(args[0]);
        try (URLClassLoader loader = Plugin.PluginUtils.openPluginClassLoader(root)) {
            Thread.currentThread().setContextClassLoader(loader);
            Class<?> cls = Class.forName(args[1], false, loader);
            if (cls.getClassLoader() != loader) throw new IllegalArgumentException("Unexpected plugin class");
            Class<?>[] types = new Class<?>[args.length - 3];
            Object[] params = new Object[types.length];
            for (int i = 0; i < types.length; i++) {
                String path = args[i + 3];
                switch (args[2]) {
                    case "java.nio.file.Path": types[i] = Path.class; params[i] = Path.of(path); break;
                    case "java.io.File": types[i] = File.class; params[i] = new File(path); break;
                    case "java.lang.String": types[i] = String.class; params[i] = path; break;
                    default: throw new IllegalArgumentException("Unsupported type");
                }
            }
            Method method = cls.getDeclaredMethod("process", types);
            if (!Modifier.isStatic(method.getModifiers()) || !Modifier.isPublic(method.getModifiers()))
                throw new IllegalArgumentException("Expected public static process");
            Object result = method.invoke(null, params);
            if (Boolean.FALSE.equals(result)) throw new IllegalStateException("Plugin reported failure");
        }
    }

    public static void main(String[] args) {
        try {
            if (!java.awt.GraphicsEnvironment.isHeadless()) throw new IllegalStateException("Headless mode required");
            if (args[0].equals("--table")) table(args[1], args[2], args[3]);
            else plugin(args);
            System.exit(0);
        } catch (Throwable ex) {
            if (ex instanceof InvocationTargetException && ex.getCause() != null) ex = ex.getCause();
            System.err.println(ex);
            System.exit(1);
        }
    }
}
