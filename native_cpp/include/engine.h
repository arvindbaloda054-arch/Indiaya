#pragma once
#include <string>
#include <vector>
#include <map>
#include <nlohmann/json.hpp>

namespace indiaya::native {

// Supported commands the C++ engine understands
enum class CppCommand {
    SYSINFO,
    BENCH,
    ECHO,
    VERSION,
    QUIT,
    RACE_GAME,
    UNKNOWN
};

// A JSON-line command from Python
struct CppCommandInput {
    CppCommand cmd;
    std::string payload;  // free-form JSON string from Python
};

// A JSON-line response to Python
struct CppResponseOutput {
    bool ok = false;
    CppCommand cmd = CppCommand::UNKNOWN;
    std::string data;     // JSON-encoded result
    std::string error;    // error message if !ok
};

// Initialize the engine (check resources, etc.)
bool engine_init();

// Process one JSON-line command; returns true if a response was produced
bool engine_process_line(const std::string& input_line, std::string& output_line);

// Cleanup / shutdown the engine
void engine_cleanup();

// Get the list of command names that Python can dispatch
std::vector<std::string> engine_list_commands();

} // namespace indiaya::native
