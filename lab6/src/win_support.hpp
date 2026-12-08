#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <string>
#include <string_view>

std::string utf8(std::wstring_view value);
void log_event(const char* operation, std::wstring_view object,
               const std::string& result, DWORD code = ERROR_SUCCESS);
void log_error(const char* api, const char* operation, std::wstring_view object, DWORD code);

class RegistryKey {
public:
    RegistryKey(const std::wstring& path, size_t& errors) : path_(path), errors_(errors) {}
    RegistryKey(const RegistryKey&) = delete;
    RegistryKey& operator=(const RegistryKey&) = delete;
    ~RegistryKey();

    HKEY get() const { return key_; }
    HKEY* out() { return &key_; }

private:
    HKEY key_ = nullptr;
    const std::wstring& path_;
    size_t& errors_;
};
