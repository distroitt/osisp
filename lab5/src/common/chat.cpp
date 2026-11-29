#include "chat.hpp"

#include <algorithm>
#include <charconv>
#include <cstdio>
#include <iostream>
#include <syncstream>

namespace chat {
namespace {
std::string error_text(int code) {
    wchar_t buffer[512]{};
    const DWORD length = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
        nullptr, static_cast<DWORD>(code), 0, buffer, static_cast<DWORD>(std::size(buffer)), nullptr);
    const auto text = utf8(std::wstring_view(buffer, length));
    const auto last = text.find_last_not_of(" \r\n\t");
    return last == std::string::npos ? "No system description" : text.substr(0, last + 1);
}

bool transfer(SOCKET socket, char* read_data, const char* write_data, std::size_t size,
              Deadline deadline, bool allow_eof) {
    const bool writing = write_data != nullptr;
    const char* operation = writing ? "send" : "recv";
    std::size_t offset = 0;
    while (offset < size) {
        if (!ready(socket, writing, deadline)) throw NetError(operation, WSAETIMEDOUT);
        const int count = static_cast<int>(size - offset);
        const int result = writing ? send(socket, write_data + offset, count, 0)
                                   : recv(socket, read_data + offset, count, 0);
        if (result == SOCKET_ERROR) {
            const int code = WSAGetLastError();
            if (code == WSAEWOULDBLOCK) continue;
            throw NetError(operation, code);
        }
        if (result == 0) {
            if (writing) throw NetError(operation, WSAECONNRESET);
            if (allow_eof && offset == 0) return false;
            throw ProtocolError("TRUNCATED_FRAME");
        }
        offset += static_cast<std::size_t>(result);
    }
    return true;
}
}

NetError::NetError(std::string_view operation, int error)
    : std::runtime_error(std::string(operation) + " WSA=" + std::to_string(error) +
                         " " + error_text(error)), code(error) {}

void fail(std::string_view operation) { throw NetError(operation, WSAGetLastError()); }

Winsock::Winsock() {
    WSADATA data{};
    const int result = WSAStartup(MAKEWORD(2, 2), &data);
    if (result != 0) throw NetError("WSAStartup", result);
    if (data.wVersion != MAKEWORD(2, 2)) {
        WSACleanup();
        throw NetError("WSAStartup", WSAVERNOTSUPPORTED);
    }
}
Winsock::~Winsock() { WSACleanup(); }

std::string utf8(std::wstring_view text) {
    if (text.empty()) return {};
    const int chars = static_cast<int>(text.size());
    const int bytes = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(), chars,
                                         nullptr, 0, nullptr, nullptr);
    if (bytes == 0) return {};
    std::string result(bytes, '\0');
    WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text.data(), chars,
                        result.data(), bytes, nullptr, nullptr);
    return result;
}

Options::Options(int argc, char** argv, std::initializer_list<std::string_view> allowed) {
    for (int i = 1; i < argc; i += 2) {
        const std::string option = argv[i];
        if (std::find(allowed.begin(), allowed.end(), option) == allowed.end() ||
            i + 1 >= argc || !values.emplace(option, argv[i + 1]).second) {
            throw std::invalid_argument("Invalid or repeated option: " + option);
        }
    }
}

std::string Options::get(std::string_view option, std::string fallback) const {
    const auto found = values.find(option);
    return found == values.end() ? std::move(fallback) : found->second;
}

int Options::number(std::string_view option, int fallback, int low, int high) const {
    const auto found = values.find(option);
    if (found == values.end()) return fallback;
    const auto& value = found->second;
    int result = 0;
    const auto end = value.data() + value.size();
    const auto parsed = std::from_chars(value.data(), end, result);
    if (parsed.ec != std::errc{} || parsed.ptr != end || result < low || result > high)
        throw std::invalid_argument("Invalid value for " + std::string(option));
    return result;
}

Socket tcp_socket() {
    const SOCKET value = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (value == INVALID_SOCKET) fail("socket");
    return Socket(value);
}

void configure(SOCKET socket) {
    u_long nonblocking = 1;
    if (ioctlsocket(socket, FIONBIO, &nonblocking) == SOCKET_ERROR) fail("ioctlsocket");
    const BOOL flag = TRUE;
    if (setsockopt(socket, IPPROTO_TCP, TCP_NODELAY,
                   reinterpret_cast<const char*>(&flag), sizeof flag) == SOCKET_ERROR)
        fail("setsockopt(TCP_NODELAY)");
}

sockaddr_in address(const std::string& host, int port) {
    sockaddr_in result{};
    result.sin_family = AF_INET;
    result.sin_port = htons(static_cast<u_short>(port));
    const int converted = InetPtonA(AF_INET, host.c_str(), &result.sin_addr);
    if (converted == SOCKET_ERROR) fail("InetPtonA");
    if (converted == 0) throw std::invalid_argument("Expected a numeric IPv4 address");
    return result;
}

std::string endpoint(const sockaddr_in& addr) {
    char text[INET_ADDRSTRLEN]{};
    if (!InetNtopA(AF_INET, &addr.sin_addr, text, sizeof text)) fail("InetNtopA");
    return std::string(text) + ":" + std::to_string(ntohs(addr.sin_port));
}

bool ready(SOCKET socket, bool writing, Deadline deadline, bool connecting) {
    const auto remaining = std::chrono::ceil<std::chrono::microseconds>(deadline - Clock::now());
    if (remaining <= 0us) return false;
    const auto us = remaining.count();
    timeval timeout{static_cast<long>(us / 1000000), static_cast<long>(us % 1000000)};
    fd_set interest{}, exceptions{};
    FD_SET(socket, &interest);
    if (connecting) FD_SET(socket, &exceptions);
    const int count = select(0, writing ? nullptr : &interest, writing ? &interest : nullptr,
                             connecting ? &exceptions : nullptr, &timeout);
    if (count == SOCKET_ERROR) fail("select");
    return count != 0;
}

Socket open_connection(const sockaddr_in& addr, Deadline deadline) {
    auto socket = tcp_socket();
    configure(socket.get());
    if (connect(socket.get(), reinterpret_cast<const sockaddr*>(&addr), sizeof addr) == SOCKET_ERROR) {
        const int code = WSAGetLastError();
        if (code != WSAEWOULDBLOCK) throw NetError("connect", code);
        if (!ready(socket.get(), true, deadline, true)) throw NetError("connect", WSAETIMEDOUT);
        int error = 0;
        int length = sizeof error;
        if (getsockopt(socket.get(), SOL_SOCKET, SO_ERROR,
                       reinterpret_cast<char*>(&error), &length) == SOCKET_ERROR) fail("getsockopt");
        if (error != 0) throw NetError("connect", error);
    }
    return socket;
}

std::size_t send_frame(SOCKET socket, std::string_view payload, Deadline deadline) {
    if (payload.empty() || payload.size() > max_frame) throw ProtocolError("BAD_LENGTH");
    const auto length = htonl(static_cast<u_long>(payload.size()));
    std::string data(reinterpret_cast<const char*>(&length), sizeof length);
    data.append(payload);
    transfer(socket, nullptr, data.data(), data.size(), deadline, false);
    return data.size();
}

bool receive_frame(SOCKET socket, std::string& payload, Deadline deadline) {
    std::uint32_t length = 0;
    if (!transfer(socket, reinterpret_cast<char*>(&length), nullptr, sizeof length, deadline, true))
        return false;
    length = ntohl(length);
    if (length == 0 || length > max_frame) throw ProtocolError("BAD_LENGTH");
    payload.resize(length);
    return transfer(socket, payload.data(), nullptr, length, deadline, false);
}

std::string encode(std::string_view type, std::uint32_t id, std::string_view body) {
    std::string result = "1\t";
    result.append(type).append("\t").append(std::to_string(id));
    if (!body.empty()) result.append("\t").append(body);
    return result;
}

std::pair<std::string_view, std::string_view> split(std::string_view value, char separator) {
    const auto position = value.find(separator);
    if (position == std::string_view::npos) return {value, {}};
    return {value.substr(0, position), value.substr(position + 1)};
}

Frame decode(std::string_view payload) {
    if (!valid_text(payload)) throw ProtocolError("BAD_ENCODING");
    const auto [version, rest] = split(payload, '\t');
    if (version != "1") throw ProtocolError("BAD_VERSION");
    const auto [type, contents] = split(rest, '\t');
    const auto [number, body] = split(contents, '\t');
    if (type.empty() || number.empty() || (body.empty() && contents.ends_with('\t')))
        throw ProtocolError("BAD_FIELDS");
    std::uint32_t id = 0;
    const auto end = number.data() + number.size();
    const auto parsed = std::from_chars(number.data(), end, id);
    if (parsed.ec != std::errc{} || parsed.ptr != end || id == 0) throw ProtocolError("BAD_ID");
    return {std::string(type), id, std::string(body)};
}

bool valid_name(std::string_view name) {
    return !name.empty() && name.size() <= 24 && std::ranges::all_of(name, [](char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
               (c >= '0' && c <= '9') || c == '_';
    });
}

bool valid_text(std::string_view value) {
    return !value.empty() && value.find_first_of(std::string_view("\r\n\0", 3)) == value.npos &&
           MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, value.data(),
                               static_cast<int>(value.size()), nullptr, 0) != 0;
}

long long counter() {
    LARGE_INTEGER value{};
    QueryPerformanceCounter(&value);
    return value.QuadPart;
}

double elapsed_us(long long start) {
    static const auto frequency = [] {
        LARGE_INTEGER value{};
        QueryPerformanceFrequency(&value);
        return value.QuadPart;
    }();
    return static_cast<double>(counter() - start) * 1000000.0 / static_cast<double>(frequency);
}

void log(std::string_view role, std::string_view user, std::string_view peer,
         std::string_view operation, std::uint32_t id, std::string_view status) {
    SYSTEMTIME now{};
    GetLocalTime(&now);
    char timestamp[24]{};
    snprintf(timestamp, sizeof timestamp, "%02u:%02u:%02u.%03u",
             static_cast<unsigned>(now.wHour), static_cast<unsigned>(now.wMinute),
             static_cast<unsigned>(now.wSecond), static_cast<unsigned>(now.wMilliseconds));
    std::osyncstream(std::cerr) << '[' << timestamp << "] " << role << " user=" << user
        << " peer=" << peer << " op=" << operation << " id=" << id << ' ' << status << '\n';
}
}
