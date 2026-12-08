#include "win_support.hpp"
#include "seed.hpp"

#include <algorithm>
#include <array>
#include <cstdio>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <system_error>
#include <vector>

struct Root {
    HKEY handle;
    std::wstring name;
    std::wstring subkey;

    std::wstring path() const {
        return subkey.empty() ? name : name + L"\\" + subkey;
    }
};

bool equal_name(std::wstring_view left, std::wstring_view right) {
    const int result = CompareStringOrdinal(left.data(), static_cast<int>(left.size()),
                                            right.data(), static_cast<int>(right.size()), TRUE);
    if (!result) throw std::system_error(GetLastError(), std::system_category(), "CompareStringOrdinal");
    return result == CSTR_EQUAL;
}

Root parse_root(std::wstring_view path) {
    struct Hive { HKEY key; const wchar_t* full; const wchar_t* alias; };
    const Hive hives[] = {
        {HKEY_CURRENT_USER, L"HKEY_CURRENT_USER", L"HKCU"},
        {HKEY_LOCAL_MACHINE, L"HKEY_LOCAL_MACHINE", L"HKLM"},
        {HKEY_CLASSES_ROOT, L"HKEY_CLASSES_ROOT", L"HKCR"},
        {HKEY_USERS, L"HKEY_USERS", L"HKU"},
        {HKEY_CURRENT_CONFIG, L"HKEY_CURRENT_CONFIG", L"HKCC"},
    };
    const auto separator = path.find(L'\\');
    const auto hive = path.substr(0, separator);
    if (!hive.empty()) {
        for (const auto& entry : hives) {
            if (equal_name(hive, entry.full) || equal_name(hive, entry.alias)) {
                std::wstring subkey;
                if (separator != std::wstring_view::npos) subkey = path.substr(separator + 1);
                if (!subkey.empty() && (subkey.front() == L'\\' || subkey.back() == L'\\' ||
                                        subkey.find(L"\\\\") != std::wstring::npos)) {
                    throw std::invalid_argument("Invalid initial registry path");
                }
                return {entry.key, entry.full, subkey};
            }
        }
    }
    throw std::invalid_argument("Unknown registry root");
}

bool contains_name(std::wstring_view name, std::wstring_view pattern) {
    if (name.size() < pattern.size()) return false;
    for (size_t i = 0; i <= name.size() - pattern.size(); ++i) {
        if (equal_name(name.substr(i, pattern.size()), pattern)) return true;
    }
    return false;
}

struct SearchResult {
    size_t visited = 0;
    size_t errors = 0;
    std::vector<std::wstring> matches;
};

void walk(HKEY parent, const wchar_t* subkey, const std::wstring& path, unsigned remaining,
          std::wstring_view pattern, SearchResult& result) {
    RegistryKey key(path, result.errors);
    LSTATUS status = RegOpenKeyExW(parent, subkey, 0, KEY_ENUMERATE_SUB_KEYS, key.out());
    if (status != ERROR_SUCCESS) {
        ++result.errors;
        log_error("RegOpenKeyExW", "REG_OPEN", path, status);
        return;
    }
    if (!remaining) return;

    std::array<wchar_t, 256> name{};
    for (DWORD index = 0;; ++index) {
        DWORD length = static_cast<DWORD>(name.size());
        status = RegEnumKeyExW(key.get(), index, name.data(), &length, nullptr, nullptr, nullptr, nullptr);
        if (status == ERROR_NO_MORE_ITEMS) return;
        if (status != ERROR_SUCCESS) {
            ++result.errors;
            log_error("RegEnumKeyExW", "REG_ENUM", path, status);
            return;
        }
        ++result.visited;
        const std::wstring child = path + L"\\" + std::wstring(name.data(), length);
        if (contains_name({name.data(), length}, pattern)) result.matches.push_back(child);
        if (remaining > 1) walk(key.get(), name.data(), child, remaining - 1, pattern, result);
    }
}

LONGLONG counter() {
    LARGE_INTEGER ticks{};
    if (!QueryPerformanceCounter(&ticks)) {
        throw std::system_error(GetLastError(), std::system_category(), "QueryPerformanceCounter");
    }
    return ticks.QuadPart;
}

LONGLONG frequency() {
    LARGE_INTEGER ticks{};
    if (!QueryPerformanceFrequency(&ticks)) {
        throw std::system_error(GetLastError(), std::system_category(), "QueryPerformanceFrequency");
    }
    return ticks.QuadPart;
}

std::string csv_field(std::string_view value) {
    std::string field = "\"";
    for (char character : value) {
        if (character == '"') field += '"';
        field += character;
    }
    return field + '"';
}

bool write_csv(const std::wstring& file, const std::vector<std::wstring>& paths) {
    std::string csv = "\xEF\xBB\xBFpath\r\n";
    for (const auto& path : paths) csv += csv_field(utf8(path)) + "\r\n";

    const HANDLE out = CreateFileW(file.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS,
                                   FILE_ATTRIBUTE_NORMAL, nullptr);
    if (out == INVALID_HANDLE_VALUE) {
        log_error("CreateFileW", "CSV_EXPORT", file, GetLastError());
        return false;
    }

    DWORD write_error = ERROR_SUCCESS;
    for (size_t offset = 0; offset < csv.size();) {
        const auto size = static_cast<DWORD>(std::min<size_t>(csv.size() - offset, 1024 * 1024));
        DWORD written = 0;
        if (!WriteFile(out, csv.data() + offset, size, &written, nullptr)) {
            write_error = GetLastError();
            break;
        }
        if (!written) {
            write_error = ERROR_WRITE_FAULT;
            break;
        }
        offset += written;
    }

    const DWORD close_error = CloseHandle(out) ? ERROR_SUCCESS : GetLastError();
    if (write_error) log_error("WriteFile", "CSV_EXPORT", file, write_error);
    if (close_error) log_error("CloseHandle", "CSV_EXPORT", file, close_error);
    return !write_error && !close_error;
}

unsigned parse_depth(std::wstring_view value) {
    if (value.empty() || value.size() > 3 ||
        !std::all_of(value.begin(), value.end(), [](wchar_t c) { return c >= L'0' && c <= L'9'; })) {
        throw std::invalid_argument("Depth must be an integer from 0 to 512");
    }
    const unsigned depth = std::stoul(std::wstring(value));
    if (depth > 512) throw std::invalid_argument("Depth must be an integer from 0 to 512");
    return depth;
}

int search(const Root& root, std::wstring_view pattern, unsigned depth, const std::wstring& output) {
    if (pattern.empty()) throw std::invalid_argument("Search pattern is empty");
    const auto path = root.path();
    if (output.empty()) throw std::invalid_argument("CSV path is empty");

    SearchResult result;
    const auto clock = frequency();
    log_event("SEARCH_START", path, "status=OK depth=" + std::to_string(depth));
    const auto start = counter();
    walk(root.handle, root.subkey.c_str(), path, depth, pattern, result);
    const double search_ms = 1000.0 * static_cast<double>(counter() - start) / clock;
    log_event("SEARCH_END", path, std::string("status=") + (result.errors ? "ERROR" : "OK") +
              " visited=" + std::to_string(result.visited) + " matched=" +
              std::to_string(result.matches.size()) + " errors=" + std::to_string(result.errors));
    if (result.errors) return 1;

    std::sort(result.matches.begin(), result.matches.end());
    const auto export_start = counter();
    if (!write_csv(output, result.matches)) return 1;
    const double export_ms = 1000.0 * static_cast<double>(counter() - export_start) / clock;
    log_event("CSV_EXPORT", output, "status=OK rows=" + std::to_string(result.matches.size()));

    for (const auto& match : result.matches) std::cout << utf8(match) << '\n';
    std::cout << std::fixed << std::setprecision(6)
              << "search_ms=" << search_ms << " export_ms=" << export_ms
              << " visited=" << result.visited << " matched=" << result.matches.size()
              << " errors=" << result.errors << '\n';
    return 0;
}

void usage() {
    std::fputs("Usage:\n"
               "  lab06 search <root-key> <pattern> <depth:0..512> <output.csv>\n"
               "  lab06 seed <student-id:001..032> <run-id> <standard|individual>\n", stderr);
}

int wmain(int argc, wchar_t** argv) {
    if (argc == 2 && std::wstring_view(argv[1]) == L"--help") {
        usage();
        return 0;
    }
    try {
        if (argc == 6 && std::wstring_view(argv[1]) == L"search") {
            return search(parse_root(argv[2]), argv[3], parse_depth(argv[4]), argv[5]);
        }
        if (argc == 5 && std::wstring_view(argv[1]) == L"seed") {
            return seed_tree(argv[2], argv[3], argv[4]);
        }
        throw std::invalid_argument("Invalid command or number of arguments");
    } catch (const std::invalid_argument& error) {
        log_event("ARGUMENTS", L"command line", std::string("status=ERROR message=") + error.what());
        usage();
        return 2;
    } catch (const std::system_error& error) {
        log_error(error.what(), "SYSTEM", L"search", error.code().value());
        return 1;
    } catch (const std::exception& error) {
        log_event("RUN", L"search", std::string("status=ERROR message=") + error.what());
        return 1;
    }
}
