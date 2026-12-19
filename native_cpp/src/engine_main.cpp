#include "engine.h"
#include <iostream>
#include <string>

int main() {
    if (!indiaya::native::engine_init()) {
        std::cerr << "Failed to initialize C++ engine" << std::endl;
        return 1;
    }
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    std::string line;
    while (std::getline(std::cin, line)) {
        std::string response;
        if (indiaya::native::engine_process_line(line, response)) {
            std::cout << response << std::endl;
            std::cout.flush();
        }
        std::string cmd = line;
        // Trim to check for quit
        auto trim = [](std::string& s) {
            size_t start = s.find_first_not_of(" \t\r\n");
            if (start == std::string::npos) { s.clear(); return; }
            size_t end = s.find_last_not_of(" \t\r\n");
            s = s.substr(start, end - start + 1);
        };
        trim(cmd);
        if (cmd == "quit" || cmd == "exit") break;
    }
    indiaya::native::engine_cleanup();
    return 0;
}
