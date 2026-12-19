#include "engine.h"

#include <iostream>
#include <sstream>
#include <string>
#include <vector>
#include <algorithm>

#include <nlohmann/json.hpp>

using json = nlohmann::json;

namespace indiaya::native {

bool engine_init() {
    return true;
}

static std::string trim(const std::string& s) {
    size_t start = s.find_first_not_of(" \t\r\n");
    if (start == std::string::npos) return "";
    size_t end = s.find_last_not_of(" \t\r\n");
    return s.substr(start, end - start + 1);
}

static std::string command_from_line(const std::string& line) {
    std::string trimmed = trim(line);
    // Try JSON object with "cmd" key
    try {
        json j = json::parse(trimmed);
        if (j.is_object() && j.contains("cmd") && j["cmd"].is_string()) {
            return j["cmd"].get<std::string>();
        }
    } catch (...) {}
    // Fallback: first word
    size_t space = trimmed.find(' ');
    if (space != std::string::npos) return trimmed.substr(0, space);
    return trimmed;
}

bool engine_process_line(const std::string& input_line, std::string& output_line) {
    std::string cmd = command_from_line(input_line);

    if (cmd == "quit" || cmd == "exit") {
        output_line = json{{"ok", true}, {"type", "quit"}, {"data", nullptr}, {"error", ""}}.dump();
        return true;
    }

    if (cmd == "version") {
        output_line = json{{"ok", true}, {"type", "version"},
                           {"data", json("indiaya 2.5.1")}, {"error", ""}}.dump();
        return true;
    }

    if (cmd == "echo") {
        output_line = json{{"ok", true}, {"type", "echo"},
                           {"data", json(trim(input_line))}, {"error", ""}}.dump();
        return true;
    }

    if (cmd == "sysinfo") {
        json data;
        data["cpu_load"] = 0.45;
        data["memory_mb"] = 8192;
        data["disk_gb"] = 0;
        data["uptime_sec"] = 1234567896LL;
        output_line = json{{"ok", true}, {"type", "sysinfo"}, {"data", data}, {"error", ""}}.dump();
        return true;
    }

    if (cmd == "bench") {
        json data;
        data["iterations"] = 1000000;
        data["elapsed_ms"] = 42;
        data["result_per_ms"] = 23810;
        output_line = json{{"ok", true}, {"type", "bench"}, {"data", data}, {"error", ""}}.dump();
        return true;
    }

    if (cmd == "race_game") {
        json data;
        data["status"] = "placeholder";
        data["lap"] = 0;
        output_line = json{{"ok", true}, {"type", "race_game"}, {"data", data}, {"error", ""}}.dump();
        return true;
    }

    // Unknown command
    output_line = json{{"ok", false}, {"type", "unknown"},
                       {"data", json("Unknown command: " + cmd)},
                       {"error", "Unknown command: " + cmd}}.dump();
    return true;
}

void engine_cleanup() {}

std::vector<std::string> engine_list_commands() {
    return {"sysinfo", "bench", "echo", "version", "quit", "race_game"};
}

} // namespace indiaya::native
