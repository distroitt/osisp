#include "win_support.hpp"

#include <cstdio>
#include <sstream>
#include <system_error>

std::string utf8(std::wstring_view value) {
    if (value.empty()) return {};
    const int size = static_cast<int>(value.size());
    const int bytes = WideCharToMultiByte(CP_UTF8, 0, value.data(), size, nullptr, 0, nullptr, nullptr);
    if (!bytes) throw std::system_error(GetLastError(), std::system_category(), "WideCharToMultiByte");
    std::string result(bytes, '\0');
    if (!WideCharToMultiByte(CP_UTF8, 0, value.data(), size, result.data(), bytes, nullptr, nullptr)) {
        throw std::system_error(GetLastError(), std::system_category(), "WideCharToMultiByte");
    }
    return result;
}

void log_event(const char* operation, std::wstring_view object, const std::string& result, DWORD code) {
    SYSTEMTIME now{};
    GetLocalTime(&now);
    std::ostringstream line;
    char time[32];
    std::snprintf(time, sizeof(time), "%02u:%02u:%02u.%03u", unsigned(now.wHour),
                  unsigned(now.wMinute), unsigned(now.wSecond), unsigned(now.wMilliseconds));
    line << '[' << time << "] " << operation << " object=" << utf8(object) << ' ' << result;
    if (code != ERROR_SUCCESS) line << " code=" << code;
    line << '\n';
    std::fputs(line.str().c_str(), stderr);
}

void log_error(const char* api, const char* operation, std::wstring_view object, DWORD code) {
    wchar_t buffer[512]{};
    const DWORD length = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS,
                                        nullptr, code, 0, buffer, 512, nullptr);
    std::wstring message(buffer, length);
    while (!message.empty() && (message.back() == L'\r' || message.back() == L'\n')) {
        message.pop_back();
    }
    log_event(operation, object, std::string("status=ERROR api=") + api + " message=" +
              (length ? utf8(message) : "System message unavailable"), code);
}

RegistryKey::~RegistryKey() {
    if (!key_) return;
    const LSTATUS status = RegCloseKey(key_);
    if (status != ERROR_SUCCESS) {
        ++errors_;
        try {
            log_error("RegCloseKey", "REG_CLOSE", path_, status);
        } catch (...) {
            std::fputs("REG_CLOSE status=ERROR\n", stderr);
        }
    }
}
