#include "chat.hpp"

#include <atomic>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <syncstream>
#include <thread>

using namespace chat;

namespace {
Frame check_response(std::string_view payload) {
    auto frame = decode(payload);
    if (frame.type == "MESSAGE") {
        const auto [sender, rest] = split(frame.body, '\t');
        const auto [recipient, message] = split(rest, '\t');
        if (valid_name(sender) && valid_name(recipient) && message.size() <= max_text &&
            valid_text(message)) return frame;
    } else if ((frame.type == "OK" && (frame.body == "LOGIN" || frame.body == "SEND" ||
                frame.body == "LOGOUT")) || (frame.type == "USERS" && !frame.body.empty()) ||
               (frame.type == "ERROR" && valid_name(frame.body))) {
        return frame;
    }
    throw ProtocolError("BAD_RESPONSE");
}

bool read_console(HANDLE input, HANDLE done, std::string& line, bool& too_long) {
    std::wstring buffer;
    const HANDLE handles[] = {done, input};
    while (WaitForMultipleObjects(2, handles, FALSE, INFINITE) == WAIT_OBJECT_0 + 1) {
        INPUT_RECORD record{};
        DWORD count = 0;
        if (!ReadConsoleInputW(input, &record, 1, &count) || !count) return false;
        if (record.EventType != KEY_EVENT || !record.Event.KeyEvent.bKeyDown) continue;
        const auto key = record.Event.KeyEvent.uChar.UnicodeChar;
        if (key == 26) return false;
        if (key == L'\r') {
            std::osyncstream(std::cout) << '\n';
            line = utf8(buffer);
            return true;
        }
        if (key == L'\b' && !buffer.empty()) {
            if (buffer.back() >= 0xdc00 && buffer.back() <= 0xdfff) buffer.pop_back();
            if (!buffer.empty()) buffer.pop_back();
            std::osyncstream(std::cout) << "\b \b";
        } else if (key >= L' ' || key == L'\t') {
            if (buffer.size() >= max_frame) {
                too_long = true;
                continue;
            }
            buffer.append(record.Event.KeyEvent.wRepeatCount, key);
            const auto output = GetStdHandle(STD_OUTPUT_HANDLE);
            DWORD written = 0;
            WriteConsoleW(output, &key, 1, &written, nullptr);
        }
    }
    return false;
}

int run(int argc, char** argv) {
    const Options args(argc, argv, {"--host", "--port", "--student-id", "--id", "--timeout-ms",
                                  "--count", "--run-id"});
    const auto host = args.get("--host", "127.0.0.1");
    const int student = args.number("--student-id", 4, 0, 999);
    const int port = args.number("--port", 20000 + student, 20000, 29999);
    const auto name = args.get("--id", "alice");
    const auto run_id = args.get("--run-id", "manual");
    if (!valid_name(name) || !valid_name(run_id)) throw std::invalid_argument("Invalid --id or --run-id");
    const auto timeout = std::chrono::milliseconds(args.number("--timeout-ms", 300000, 1, 3600000));
    const int max_count = args.number("--count", 0, 0, 1000000);
    const Winsock winsock;
    const auto remote = address(host, port);
    const auto peer = endpoint(remote);
    const auto start = counter();
    auto socket = [&] {
        try {
            return open_connection(remote, Clock::now() + timeout);
        } catch (const NetError& error) {
            log("CLIENT", name, peer, "CONNECT", 0, std::string("status=ERROR ") + error.what());
            throw;
        }
    }();
    const auto connect_us = elapsed_us(start);
    const auto tx = [&](std::string_view type, std::uint32_t id, std::string_view body = {}) {
        const auto bytes = send_frame(socket.get(), encode(type, id, body), Clock::now() + timeout);
        log("CLIENT", name, peer, type, id, "status=OK bytes=" + std::to_string(bytes));
    };
    log("CLIENT", name, peer, "CONNECT", 0, "status=OK run=" + run_id);
    tx("LOGIN", 1, name);
    std::string response;
    if (!receive_frame(socket.get(), response, Clock::now() + timeout))
        throw ProtocolError("EOF_DURING_LOGIN");
    const auto login = check_response(response);
    if (login.type != "OK" || login.id != 1 || login.body != "LOGIN") throw ProtocolError(login.body);
    log("CLIENT", name, peer, "RECV", 1, "status=OK type=OK bytes=" +
        std::to_string(response.size() + 4));
    std::cout << "READY\t" << name << '\t' << std::fixed << std::setprecision(3)
              << connect_us << std::endl;
    std::cin.tie(nullptr);

    SetConsoleOutputCP(CP_UTF8);
    const HANDLE input = GetStdHandle(STD_INPUT_HANDLE);
    DWORD mode = 0;
    const bool console = GetConsoleMode(input, &mode) != FALSE;
    if (console) std::cout << "/send NAME TEXT | /list | /logout\n" << std::flush;
    const auto close_event = [](void* handle) { CloseHandle(handle); };
    const std::unique_ptr<void, decltype(close_event)> done(CreateEventW(nullptr, TRUE, FALSE, nullptr),
                                                          close_event);
    if (!done) throw std::runtime_error("CreateEventW failed");
    std::atomic_bool failed{false};
    std::atomic_uint32_t logout_id{0};
    std::jthread receiver([&] {
        bool logout_ack = false;
        try {
            std::string packet;
            while (receive_frame(socket.get(), packet, Clock::now() + timeout)) {
                const auto frame = check_response(packet);
                if (frame.type == "MESSAGE") {
                    const auto [sender, rest] = split(frame.body, '\t');
                    const auto recipient = split(rest, '\t').first;
                    if (recipient != name) throw ProtocolError("WRONG_RECIPIENT");
                }
                const bool error = frame.type == "ERROR";
                log("CLIENT", name, peer, "RECV", frame.id, "status=" +
                    std::string(error ? "ERROR" : "OK") + " type=" + frame.type +
                    " bytes=" + std::to_string(packet.size() + 4));
                std::osyncstream out(std::cout);
                out << "RX\t" << packet << std::endl;
                if (frame.type == "OK" && frame.body == "LOGOUT" && frame.id == logout_id) {
                    logout_ack = true;
                    break;
                }
            }
            if (!logout_ack) throw ProtocolError("UNEXPECTED_EOF");
        } catch (const std::exception& error) {
            failed = true;
            log("CLIENT", name, peer, "RECV", 0, std::string("status=ERROR ") + error.what());
        }
        SetEvent(done.get());
    });

    std::uint32_t id = 1;
    int sent = 0;
    try {
        std::string line;
        while (logout_id == 0 && !failed) {
            bool too_long = false;
            const bool read = console ? read_console(input, done.get(), line, too_long)
                                      : static_cast<bool>(std::getline(std::cin, line));
            if (failed) break;
            if (!read) line = "/logout";
            if (!line.empty() && line.back() == '\r') line.pop_back();
            const auto [command, rest] = split(line, ' ');
            if (too_long || id == (std::numeric_limits<std::uint32_t>::max)()) {
                log("CLIENT", name, peer, "INPUT", id, "status=ERROR LIMIT_REACHED");
                if (!too_long) break;
                continue;
            }
            if (command == "/send") {
                const auto [recipient, message] = split(rest, ' ');
                if (!valid_name(recipient) || message.size() > max_text || !valid_text(message) ||
                    (max_count && sent >= max_count)) {
                    log("CLIENT", name, peer, "INPUT", id, "status=ERROR BAD_SEND_OR_COUNT");
                    continue;
                }
                tx("SEND", ++id, std::string(recipient) + "\t" + std::string(message));
                ++sent;
            } else if (line == "/list") {
                tx("LIST_USERS", ++id);
            } else if (line == "/logout") {
                logout_id = ++id;
                tx("LOGOUT", id);
            } else if (!line.empty()) {
                log("CLIENT", name, peer, "INPUT", id, "status=ERROR UNKNOWN_COMMAND");
            }
        }
    } catch (const std::exception& error) {
        failed = true;
        log("CLIENT", name, peer, "SEND", id, std::string("status=ERROR ") + error.what());
    }
    shutdown(socket.get(), logout_id && !failed ? SD_SEND : SD_BOTH);
    receiver.join();
    log("CLIENT", name, peer, "DISCONNECT", id, failed ? "status=ERROR" : "status=OK");
    return failed ? 1 : 0;
}
}

int main(int argc, char** argv) {
    try {
        return run(argc, argv);
    } catch (const std::exception& error) {
        log("CLIENT", "-", "-", "FAIL", 0, error.what());
        return 1;
    }
}
