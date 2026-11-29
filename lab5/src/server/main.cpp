    #include "chat.hpp"

#include <atomic>
#include <iostream>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

using namespace chat;

namespace {
std::atomic_bool stop_requested{false};

BOOL WINAPI console_control(DWORD event) {
    if (event != CTRL_C_EVENT && event != CTRL_BREAK_EVENT) return FALSE;
    stop_requested = true;
    return TRUE;
}

struct Session {
    Socket socket;
    std::string peer;
    std::string name;
    std::mutex writes;
    bool closed = false;
    std::atomic_bool done{false};

    Session(Socket connection, std::string address)
        : socket(std::move(connection)), peer(std::move(address)) {}

    void close() {
        const std::lock_guard lock(writes);
        if (!closed) {
            closed = true;
            shutdown(socket.get(), SD_BOTH);
        }
    }
};

using Participant = std::shared_ptr<Session>;

class ChatServer {
    std::mutex roster_mutex_;
    std::map<std::string, Participant, std::less<>> roster_;
    std::chrono::milliseconds timeout_;

    bool transmit_locked(Session& session, std::string_view type, std::uint32_t id,
                         std::string_view body, bool last = false) {
        if (session.closed) return false;
        try {
            const auto bytes = send_frame(session.socket.get(), encode(type, id, body),
                                          Clock::now() + timeout_);
            log("SERVER", session.name.empty() ? "-" : session.name, session.peer,
                type, id, "status=OK bytes=" + std::to_string(bytes));
            if (last) {
                session.closed = true;
                shutdown(session.socket.get(), SD_SEND);
            }
            return true;
        } catch (const NetError& error) {
            session.closed = true;
            shutdown(session.socket.get(), SD_BOTH);
            log("SERVER", session.name.empty() ? "-" : session.name, session.peer, type, id,
                std::string("status=ERROR ") + error.what());
            return false;
        }
    }

    bool reply(Session& session, std::string_view type, std::uint32_t id, std::string_view body,
               bool last = false) {
        const std::lock_guard lock(session.writes);
        return transmit_locked(session, type, id, body, last);
    }

    bool register_name(const Participant& session, const std::string& name) {
        const std::lock_guard lock(roster_mutex_);
        if (roster_.contains(name)) return false;
        session->name = name;
        roster_.emplace(name, session);
        return true;
    }

    void unregister(const Participant& session) {
        const std::lock_guard lock(roster_mutex_);
        const auto position = roster_.find(session->name);
        if (position != roster_.end() && position->second == session) roster_.erase(position);
    }

    std::string users() {
        const std::lock_guard lock(roster_mutex_);
        std::string names;
        for (const auto& [name, session] : roster_) {
            if (!names.empty()) names += ',';
            names += name;
        }
        return names;
    }

    Participant find_user(std::string_view name) {
        const std::lock_guard lock(roster_mutex_);
        const auto position = roster_.find(name);
        return position == roster_.end() ? nullptr : position->second;
    }

    bool process(const Participant& session, const Frame& frame) {
        const auto& [type, id, body] = frame;
        if (type != "LOGIN" && type != "SEND" && type != "LIST_USERS" && type != "LOGOUT")
            return reply(*session, "ERROR", id, "UNKNOWN_COMMAND");
        if (type == "LOGIN") {
            if (!session->name.empty()) return reply(*session, "ERROR", id, "ALREADY_LOGGED_IN");
            if (!valid_name(body)) return reply(*session, "ERROR", id, "BAD_NAME");
            const std::lock_guard lock(session->writes);
            if (!register_name(session, body))
                return transmit_locked(*session, "ERROR", id, "NAME_IN_USE");
            return transmit_locked(*session, "OK", id, "LOGIN");
        }
        if (session->name.empty()) return reply(*session, "ERROR", id, "LOGIN_REQUIRED");
        if (type == "SEND") {
            const auto start = counter();
            const auto [recipient, message] = split(body, '\t');
            if (!valid_name(recipient) || message.size() > max_text || !valid_text(message))
                return reply(*session, "ERROR", id, "BAD_SEND");
            const auto target = find_user(recipient);
            if (!target) return reply(*session, "ERROR", id, "NO_SUCH_USER");
            const auto payload = session->name + "\t" + body;
            const auto route_us = elapsed_us(start);
            const bool delivered = reply(*target, "MESSAGE", id, payload);
            log("SERVER", session->name, session->peer, "ROUTE", id,
                std::string(delivered ? "status=OK" : "status=ERROR") +
                " to=" + std::string(recipient) + " route_us=" + std::to_string(route_us));
            return delivered ? reply(*session, "OK", id, "SEND")
                             : reply(*session, "ERROR", id, "DELIVERY_FAILED");
        }
        if (!body.empty()) return reply(*session, "ERROR", id, "BAD_FIELDS");
        if (type == "LIST_USERS") return reply(*session, "USERS", id, users());
        unregister(session);
        reply(*session, "OK", id, "LOGOUT", true);
        return false;
    }

public:
    explicit ChatServer(std::chrono::milliseconds timeout) : timeout_(timeout) {}

    void serve(const Participant& session) {
        const auto who = [&] { return session->name.empty() ? "-" : session->name.c_str(); };
        std::uint32_t last_id = 0;
        std::string status = "status=EOF";
        try {
            std::string payload;
            while (!stop_requested &&
                   receive_frame(session->socket.get(), payload, Clock::now() + timeout_)) {
                const auto frame = decode(payload);
                log("SERVER", who(), session->peer, "RECV", frame.id, "status=OK type=" +
                    frame.type + " bytes=" + std::to_string(payload.size() + 4));
                if (frame.id <= last_id) {
                    if (!reply(*session, "ERROR", frame.id, "BAD_SEQUENCE")) break;
                    continue;
                }
                last_id = frame.id;
                if (!process(session, frame)) {
                    status = "status=ENDED type=" + frame.type;
                    break;
                }
            }
        } catch (const std::exception& error) {
            status = std::string("status=ERROR ") + error.what();
        }
        unregister(session);
        session->close();
        log("SERVER", who(), session->peer, "DISCONNECT", last_id, status);
        session->done = true;
    }
};

struct Worker {
    Participant session;
    std::jthread thread;
};

int run(int argc, char** argv) {
    const Options args(argc, argv, {"--host", "--port", "--student-id", "--timeout-ms",
                                  "--max-sessions", "--run-id"});
    const auto host = args.get("--host", "127.0.0.1");
    const int student = args.number("--student-id", 4, 0, 999);
    const int port = args.number("--port", 20000 + student, 20000, 29999);
    const auto timeout = std::chrono::milliseconds(args.number("--timeout-ms", 300000, 1, 3600000));
    const int limit = args.number("--max-sessions", 0, 0, 1000000);
    const auto run_id = args.get("--run-id", "manual");
    if (!valid_name(run_id)) throw std::invalid_argument("Invalid --run-id");
    const Winsock winsock;
    auto listener = tcp_socket();
    const BOOL exclusive = TRUE;
    if (setsockopt(listener.get(), SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
                   reinterpret_cast<const char*>(&exclusive), sizeof exclusive) == SOCKET_ERROR)
        fail("setsockopt(SO_EXCLUSIVEADDRUSE)");
    u_long nonblocking = 1;
    if (ioctlsocket(listener.get(), FIONBIO, &nonblocking) == SOCKET_ERROR) fail("ioctlsocket");
    const auto local = address(host, port);
    if (bind(listener.get(), reinterpret_cast<const sockaddr*>(&local), sizeof local) == SOCKET_ERROR)
        fail("bind");
    if (listen(listener.get(), SOMAXCONN) == SOCKET_ERROR) fail("listen");
    SetConsoleCtrlHandler(console_control, TRUE);
    ChatServer server(timeout);
    std::vector<Worker> workers;
    workers.reserve(64);
    const auto local_endpoint = endpoint(local);
    log("SERVER", "-", local_endpoint, "START", 0, "status=OK run=" + run_id);
    std::cout << "READY\t" << local_endpoint << std::endl;

    int accepted = 0;
    try {
        while (!stop_requested) {
            std::erase_if(workers, [](const Worker& worker) { return worker.session->done.load(); });
            if (limit && accepted >= limit) {
                if (workers.empty()) break;
                std::this_thread::sleep_for(10ms);
                continue;
            }
            if (!ready(listener.get(), false, Clock::now() + 100ms)) continue;
            sockaddr_in remote{};
            int size = sizeof remote;
            const SOCKET raw = accept(listener.get(), reinterpret_cast<sockaddr*>(&remote), &size);
            if (raw == INVALID_SOCKET) {
                const int code = WSAGetLastError();
                if (code == WSAEWOULDBLOCK) continue;
                throw NetError("accept", code);
            }
            Socket socket(raw);
            ++accepted;
            if (workers.size() >= 64) {
                log("SERVER", "-", endpoint(remote), "ACCEPT", 0, "status=ERROR SERVER_FULL");
                continue;
            }
            configure(socket.get());
            const auto session = std::make_shared<Session>(std::move(socket), endpoint(remote));
            log("SERVER", "-", session->peer, "ACCEPT", 0, "status=OK");
            workers.push_back({session, std::jthread([&server, session] { server.serve(session); })});
        }
    } catch (...) {
        for (const auto& worker : workers) worker.session->close();
        throw;
    }
    for (const auto& worker : workers) worker.session->close();
    workers.clear();
    log("SERVER", "-", local_endpoint, "STOP", 0, "status=OK run=" + run_id);
    return 0;
}
}

int main(int argc, char** argv) {
    try {
        return run(argc, argv);
    } catch (const std::exception& error) {
        log("SERVER", "-", "-", "FAIL", 0, error.what());
        return 1;
    }
}
