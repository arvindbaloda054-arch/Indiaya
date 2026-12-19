cmake_minimum_required(VERSION 3.16)
project(indiaya_native_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(indiaya_engine src/engine.cpp)

include_directories(include)
target_link_libraries(indiaya_engine PUBLIC nlohmann_json::nlohmann_json)

add_executable(engine src/engine_main.cpp)
target_link_libraries(engine PRIVATE indiaya_engine)
