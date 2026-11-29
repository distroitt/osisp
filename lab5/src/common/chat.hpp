#pragma once

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

#include <chrono>
#include <cstdint>
#include <map>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

namespace chat {
using Clock = std::chrono::steady_clock;
using Deadline = Clock::time_point;
using namespace std::chrono_literals;
constexpr std::uint32_t max_frame = 65536;
constexpr std::size_t max_text = 4096;

struct NetError : std::runtime_error {
    int code;
    NetError(std::string_view operation, int error);
};
struct ProtocolError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

class Winsock {
public:
    Winsock();
    ~Winsock();
    Winsock(const Winsock&) = delete;
    Winsock& operator=(const Winsock&) = delete;
};

class Socket {
    SOCKET value_;
public:
    explicit Socket(SOCKET value) : value_(value) {}
    ~Socket() { if (value_ != INVALID_SOCKET) closesocket(value_); }
    Socket(Socket&& other) noexcept : value_(std::exchange(other.value_, INVALID_SOCKET)) {}
    Socket(const Socket&) = delete;
    Socket& operator=(const Socket&) = delete;
    SOCKET get() const { return value_; }
};

struct Options {
    std::map<std::string, std::string, std::less<>> values;
    Options(int argc, char** argv, std::initializer_list<std::string_view> allowed);
    std::string get(std::string_view option, std::string fallback) const;
    int number(std::string_view option, int fallback, int low, int high) const;
};

struct Frame {
    std::string type;
    std::uint32_t id;
    std::string body;
};

Socket tcp_socket();
void configure(SOCKET socket);
sockaddr_in address(const std::string& host, int port);
std::string endpoint(const sockaddr_in& addr);
std::string utf8(std::wstring_view text);
bool ready(SOCKET socket, bool writing, Deadline deadline, bool connecting = false);
Socket open_connection(const sockaddr_in& addr, Deadline deadline);
std::size_t send_frame(SOCKET socket, std::string_view payload, Deadline deadline);
bool receive_frame(SOCKET socket, std::string& payload, Deadline deadline);
std::string encode(std::string_view type, std::uint32_t id, std::string_view body = {});
Frame decode(std::string_view payload);
bool valid_name(std::string_view name);
bool valid_text(std::string_view value);
std::pair<std::string_view, std::string_view> split(std::string_view value, char separator);
long long counter();
double elapsed_us(long long start);
void log(std::string_view role, std::string_view user, std::string_view peer,
         std::string_view operation, std::uint32_t id, std::string_view status);
[[noreturn]] void fail(std::string_view operation);
}
