cmake_minimum_required(VERSION 3.20)
project(personal_tcp_chat LANGUAGES CXX)

add_library(chat_common src/common/chat.cpp)
target_include_directories(chat_common PUBLIC src/common)
target_compile_features(chat_common PUBLIC cxx_std_20)
target_compile_definitions(chat_common PUBLIC WIN32_LEAN_AND_MEAN NOMINMAX)
target_link_libraries(chat_common PUBLIC ws2_32)

foreach(role IN ITEMS server client)
    add_executable(${role} src/${role}/main.cpp)
    target_link_libraries(${role} PRIVATE chat_common)
endforeach()

if(MSVC)
    foreach(target IN ITEMS chat_common server client)
        target_compile_options(${target} PRIVATE /W4 /permissive- /utf-8)
    endforeach()
endif()
