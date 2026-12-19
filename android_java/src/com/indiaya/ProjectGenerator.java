package com.indiaya;

import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.HashMap;
import java.util.Map;

/**
 * Generates Android project scaffolding (APK/AAB) from templates.
 */
public class ProjectGenerator {

    private final String templateDir;
    private final String outputDir;

    public ProjectGenerator(String templateDir, String outputDir) {
        this.templateDir = templateDir != null ? templateDir : "tpl";
        this.outputDir = outputDir != null ? outputDir : "out";
    }

    public static class ProjectConfig {
        public String packageName;
        public String appName;
        public String activityName;
        public String minSdk;
        public String targetSdk;
        public boolean useKotlin;
        public boolean isPwa;

        public ProjectConfig() {
            this.packageName = "com.indiaya.app";
            this.appName = "IndiayaApp";
            this.activityName = "MainActivity";
            this.minSdk = "21";
            this.targetSdk = "34";
            this.useKotlin = false;
            this.isPwa = false;
        }
    }

    public Response generate(ProjectConfig config) {
        try {
            Path outPath = Paths.get(outputDir, slugify(config.appName));
            Files.createDirectories(outPath);

            // Create directory structure
            String[] dirs = {
                    "src/main/java/" + config.packageName.replace('.', '/'),
                    "src/main/res/layout",
                    "src/main/res/values",
                    "src/main/res/drawable",
                    "src/main/assets"
            };
            for (String d : dirs) {
                Files.createDirectories(outPath.resolve(d));
            }

            // Generate files
            Map<String, String> vars = new HashMap<>();
            vars.put("PACKAGE", config.packageName);
            vars.put("APP_NAME", config.appName);
            vars.put("ACTIVITY", config.activityName);
            vars.put("MIN_SDK", config.minSdk);
            vars.put("TARGET_SDK", config.targetSdk);

            writeTemplate(outPath, "build.gradle.tpl", "build.gradle", vars);
            writeTemplate(outPath, "settings.gradle.tpl", "settings.gradle", vars);
            writeTemplate(outPath, "AndroidManifest.xml.tpl", "src/main/AndroidManifest.xml", vars);
            writeTemplate(outPath, "MainActivity.java.tpl", "src/main/java/" + config.packageName.replace('.', '/') + "/" + config.activityName + ".java", vars);
            writeTemplate(outPath, "activity_main.xml.tpl", "src/main/res/layout/activity_main.xml", vars);
            writeTemplate(outPath, "strings.xml.tpl", "src/main/res/values/strings.xml", vars);

            if (config.isPwa) {
                writeTemplate(outPath, "pwa_manifest.json.tpl", "src/main/assets/manifest.json", vars);
            }

            return new Response(true, "generate", outPath.toString(), "");
        } catch (Exception e) {
            return new Response(false, "generate", "", e.getMessage());
        }
    }

    private void writeTemplate(Path outPath, String tplName, String outName, Map<String, String> vars) throws IOException {
        Path tplPath = Paths.get(templateDir, tplName);
        String content = "";
        if (Files.exists(tplPath)) {
            content = new String(Files.readAllBytes(tplPath));
        } else {
            content = getBuiltinTemplate(tplName);
        }
        for (Map.Entry<String, String> e : vars.entrySet()) {
            content = content.replace("${" + e.getKey() + "}", e.getValue());
        }
        Path outFile = outPath.resolve(outName);
        Files.createDirectories(outFile.getParent());
        try (FileWriter fw = new FileWriter(outFile.toFile())) {
            fw.write(content);
        }
    }

    private String getBuiltinTemplate(String name) {
        switch (name) {
            case "build.gradle.tpl":
                return "plugins { id 'com.android.application' }\n" +
                        "android {\n" +
                        "    namespace '${PACKAGE}'\n" +
                        "    compileSdk ${TARGET_SDK}\n" +
                        "    defaultConfig {\n" +
                        "        applicationId '${PACKAGE}'\n" +
                        "        minSdk ${MIN_SDK}\n" +
                        "        targetSdk ${TARGET_SDK}\n" +
                        "        versionCode 1\n" +
                        "        versionName '1.0'\n" +
                        "    }\n" +
                        "    buildTypes {\n" +
                        "        release {\n" +
                        "            minifyEnabled false\n" +
                        "            proguardFiles getDefaultProguardFile('proguard-android-optimize.txt'), 'proguard-rules.pro'\n" +
                        "        }\n" +
                        "    }\n" +
                        "}\n" +
                        "dependencies {\n" +
                        "    implementation 'androidx.appcompat:appcompat:1.6.1'\n" +
                        "    implementation 'com.google.android.material:material:1.9.0'\n" +
                        "    implementation 'androidx.constraintlayout:constraintlayout:2.1.4'\n" +
                        "}\n";
            case "settings.gradle.tpl":
                return "rootProject.name = '${APP_NAME}'\ninclude ':app'\n";
            case "AndroidManifest.xml.tpl":
                return "<?xml version='1.0' encoding='utf-8'?>\n" +
                        "<manifest xmlns:android='http://schemas.android.com/apk/res/android'\n" +
                        "    package='${PACKAGE}'>\n" +
                        "    <application\n" +
                        "        android:allowBackup='true'\n" +
                        "        android:icon='@mipmap/ic_launcher'\n" +
                        "        android:label='@string/app_name'\n" +
                        "        android:roundIcon='@mipmap/ic_launcher_round'\n" +
                        "        android:supportsRtl='true'\n" +
                        "        android:theme='@style/Theme.${APP_NAME}'>\n" +
                        "        <activity\n" +
                        "            android:name='${PACKAGE}.${ACTIVITY}'\n" +
                        "            android:exported='true'>\n" +
                        "            <intent-filter>\n" +
                        "                <action android:name='android.intent.action.MAIN' />\n" +
                        "                <category android:name='android.intent.category.LAUNCHER' />\n" +
                        "            </intent-filter>\n" +
                        "        </activity>\n" +
                        "    </application>\n" +
                        "</manifest>\n";
            case "MainActivity.java.tpl":
                return "package ${PACKAGE};\n\n" +
                        "import android.os.Bundle;\n" +
                        "import androidx.appcompat.app.AppCompatActivity;\n\n" +
                        "public class ${ACTIVITY} extends AppCompatActivity {\n" +
                        "    @Override\n" +
                        "    protected void onCreate(Bundle savedInstanceState) {\n" +
                        "        super.onCreate(savedInstanceState);\n" +
                        "        setContentView(R.layout.activity_main);\n" +
                        "    }\n" +
                        "}\n";
            case "activity_main.xml.tpl":
                return "<?xml version='1.0' encoding='utf-8'?>\n" +
                        "<androidx.constraintlayout.widget.ConstraintLayout\n" +
                        "    xmlns:android='http://schemas.android.com/apk/res/android'\n" +
                        "    xmlns:app='http://schemas.android.com/apk/res-auto'\n" +
                        "    android:layout_width='match_parent'\n" +
                        "    android:layout_height='match_parent'>\n" +
                        "    <TextView\n" +
                        "        android:layout_width='wrap_content'\n" +
                        "        android:layout_height='wrap_content'\n" +
                        "        android:text='@string/app_name'\n" +
                        "        app:layout_constraintBottom_toBottomOf='parent'\n" +
                        "        app:layout_constraintLeft_toLeftOf='parent'\n" +
                        "        app:layout_constraintRight_toRightOf='parent'\n" +
                        "        app:layout_constraintTop_toTopOf='parent' />\n" +
                        "</androidx.constraintlayout.widget.ConstraintLayout>\n";
            case "strings.xml.tpl":
                return "<resources>\n" +
                        "    <string name='app_name'>${APP_NAME}</string>\n" +
                        "</resources>\n";
            case "pwa_manifest.json.tpl":
                return "{\n" +
                        "  \"name\": \"${APP_NAME}\",\n" +
                        "  \"short_name\": \"${APP_NAME}\",\n" +
                        "  \"start_url\": \".\",\n" +
                        "  \"display\": \"standalone\",\n" +
                        "  \"background_color\": \"#1a1a2e\",\n" +
                        "  \"theme_color\": \"#00d4ff\",\n" +
                        "  \"icons\": []\n" +
                        "}\n";
            default:
                return "";
        }
    }

    private String slugify(String s) {
        return s.toLowerCase().replaceAll("[^a-z0-9]+", "-").replaceAll("^-|-$", "");
    }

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
}
