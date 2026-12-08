#include "seed.hpp"
#include "win_support.hpp"

#include <algorithm>
#include <array>
#include <iostream>
#include <random>
#include <stdexcept>

namespace {
using Widths = std::array<unsigned, 6>;

struct SeedState {
    size_t created = 0;
    size_t errors = 0;
};

void populate(HKEY parent, const std::wstring& path, const Widths& widths, size_t level,
              std::mt19937& random, SeedState& state) {
    if (level == widths.size()) return;

    for (unsigned index = 0; index < widths[level] && !state.errors; ++index) {
        const auto token = random();
        const wchar_t* prefix = token % 4 == 0 ? L"MaTcH_" : L"Node_";
        const std::wstring name = prefix + std::to_wstring(index) + L"_" + std::to_wstring(token);
        const std::wstring child_path = path + L"\\" + name;
        RegistryKey child(child_path, state.errors);
        const LSTATUS status = RegCreateKeyExW(parent, name.c_str(), 0, nullptr, REG_OPTION_VOLATILE,
                                              KEY_CREATE_SUB_KEY, nullptr, child.out(), nullptr);
        if (status != ERROR_SUCCESS) {
            ++state.errors;
            log_error("RegCreateKeyExW", "REG_CREATE", child_path, status);
            return;
        }
        ++state.created;
        populate(child.get(), child_path, widths, level + 1, random, state);
    }
}

bool digit(wchar_t c) {
    return c >= L'0' && c <= L'9';
}

bool identifier_char(wchar_t c) {
    return digit(c) || (c >= L'A' && c <= L'Z') || (c >= L'a' && c <= L'z') ||
           c == L'_' || c == L'-';
}
}

int seed_tree(std::wstring_view student, std::wstring_view run_id, std::wstring_view profile) {
    if (student.size() != 3 || !std::all_of(student.begin(), student.end(), digit) ||
        student < L"001" || student > L"032") {
        throw std::invalid_argument("STUDENT_ID must have three digits and be within 001..032");
    }
    if (run_id.empty() || run_id.size() > 64 ||
        !std::all_of(run_id.begin(), run_id.end(), identifier_char)) {
        throw std::invalid_argument("RUN_ID must be 1..64 ASCII letters, digits, underscores or hyphens");
    }
    if (profile != L"standard" && profile != L"individual") {
        throw std::invalid_argument("Profile must be standard or individual");
    }

    const Widths widths = profile == L"standard" ? Widths{3, 3, 2, 2, 1, 1} : Widths{4, 3, 2, 2, 1, 1};
    const auto student_number = std::stoul(std::wstring(student));
    const auto seed = 1000 + student_number * 97;
    std::mt19937 random(seed);
    const auto base = L"Software\\OSiSP\\Lab06\\Student_" + std::wstring(student);
    const auto run = L"Run_" + std::wstring(run_id);
    const auto base_path = L"HKEY_CURRENT_USER\\" + base;
    const auto path = base_path + L"\\" + run;

    SeedState state;
    {
        RegistryKey parent(base_path, state.errors);
        LSTATUS status = RegCreateKeyExW(HKEY_CURRENT_USER, base.c_str(), 0, nullptr,
                                        REG_OPTION_NON_VOLATILE, KEY_CREATE_SUB_KEY, nullptr,
                                        parent.out(), nullptr);
        if (status != ERROR_SUCCESS) {
            log_error("RegCreateKeyExW", "REG_CREATE", base_path, status);
            return 1;
        }

        RegistryKey key(path, state.errors);
        DWORD disposition = 0;
        status = RegCreateKeyExW(parent.get(), run.c_str(), 0, nullptr, REG_OPTION_VOLATILE,
                                 KEY_CREATE_SUB_KEY, nullptr, key.out(), &disposition);
        if (status == ERROR_SUCCESS && disposition == REG_OPENED_EXISTING_KEY) {
            log_error("RegCreateKeyExW", "SEED", path, ERROR_ALREADY_EXISTS);
            return 1;
        }
        if (status != ERROR_SUCCESS) {
            log_error("RegCreateKeyExW", "REG_CREATE", path, status);
            return 1;
        }

        log_event("SEED_START", path, "status=OK profile=" + utf8(profile) + " seed=" + std::to_string(seed));
        populate(key.get(), path, widths, 0, random, state);
    }

    const std::string counts = "seed=" + std::to_string(seed) +
                               " created=" + std::to_string(state.created);
    log_event("SEED_END", path, std::string(state.errors ? "status=ERROR " : "status=OK ") +
              counts + " errors=" + std::to_string(state.errors));
    if (state.errors) return 1;
    std::cout << "root=" << utf8(path) << '\n' << counts << '\n';
    return 0;
}
