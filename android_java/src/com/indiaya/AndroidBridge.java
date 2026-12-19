package com.indiaya;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.List;

public class AndroidBridge {

    private final Context ctx;
    private String adbPath;

    public AndroidBridge(Context context, String adbPath) {
        this.ctx = context;
        this.adbPath = (adbPath != null && !adbPath.isEmpty()) ? adbPath : System.getProperty("adb.path");
    }

    public static String findAdbPath() {
        if (System.getProperty("adb.path") != null && !System.getProperty("adb.path").isEmpty())
            return System.getProperty("adb.path");
        String[] candidates = {"adb", "/mnt/c/platform-tools/adb.exe",
                "/mnt/c/Android/platform-tools/adb.exe",
                "/mnt/c/Users/" + System.getProperty("user.home") + "/AppData/Local/Android/Sdk/platform-tools/adb.exe",
                "/mnt/c/Program Files/Android/platform-tools/adb.exe", "/usr/bin/adb"};
        for (String c : candidates) {
            try {
                ProcessBuilder pb = new ProcessBuilder("where", c);
                pb.redirectErrorStream(true);
                Process p = pb.start();
                BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream()));
                String line = r.readLine();
                p.waitFor(5000);
                if (line != null && !line.isEmpty())
                    return line.trim();
            } catch (Exception ignored) {}
        }
        return "";
    }

    private String runAdb(String... args) throws Exception {
        String adb = findAdbPath();
        if (adb == null || adb.isEmpty())
            throw new RuntimeException("ADB not found");
        List<String> cmd = new ArrayList<>();
        cmd.add(adb);
        for (String a : args) cmd.add(a);
        ProcessBuilder pb = new ProcessBuilder(cmd);
        pb.redirectErrorStream(true);
        Process p = pb.start();
        BufferedReader r = new BufferedReader(new InputStreamReader(p.getInputStream()));
        StringBuilder sb = new StringBuilder();
        String line;
        while ((line = r.readLine()) != null) sb.append(line).append("\n");
        p.waitFor();
        return sb.toString().trim();
    }

    public Response devices() { return exec("devices", "-l"); }
    public Response connect(String host) { return exec("connect", host); }
    public Response disconnect(String host) { return exec("disconnect", host); }
    public Response shell(String command) { return exec("shell", command); }
    public Response tap(int x, int y) { return exec("shell", "input", "tap", String.valueOf(x), String.valueOf(y)); }
    public Response swipe(int x1, int y1, int x2, int y2, long durationMs) {
        return exec("shell", "input", "swipe", String.valueOf(x1), String.valueOf(y1),
                String.valueOf(x2), String.valueOf(y2), String.valueOf(durationMs));
    }
    public Response push(String localPath) { return exec("push", localPath, "/sdcard/Download/"); }
    public Response pull(String remotePath) { return exec("pull", remotePath, "."); }
    public Response lock() { return exec("shell", "input", "keyevent", "KEYCODE_SLEEP"); }
    public Response power() { return exec("shell", "input", "keyevent", "KEYCODE_POWER"); }
    public Response unlock() { return exec("shell", "input", "keyevent", "KEYCODE_WAKEUP"); }
    public Response screenshot() { return exec("exec-out", "screencap", "-p"); }
    public Response install(String apkPath) { return exec("install", "-r", apkPath); }
    public Response launch_app(String pkg) { return exec("shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1"); }

    public static class Response {
        public final boolean ok;
        public final String type;
        public final String output;
        public final String error;
        public Response(boolean ok, String type, String output, String error) {
            this.ok = ok; this.type = type; this.output = output; this.error = error;
        }
        public String toJson() {
            return String.format("{\"ok\":%b,\"type\":\"%s\",\"output\":\"%s\",\"error\":\"%s\"}",
                    ok, type, output.replace("\"", "\\\""), error.replace("\"", "\\\""));
        }
    }

    private Response exec(String... args) {
        try {
            String out = runAdb(args);
            return new Response(true, args[0], out, "");
        } catch (Exception e) {
            return new Response(false, args.length > 0 ? args[0] : "unknown", "", e.getMessage());
        }
    }
}
