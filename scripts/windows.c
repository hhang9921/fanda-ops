#include <windows.h>
#include <wchar.h>

int WINAPI WinMain(HINSTANCE h, HINSTANCE prev, LPSTR cmd, int show) {
    static wchar_t root[32768], exe[32768], script[32768], args[65536];
    DWORD length = GetModuleFileNameW(NULL, root, 32768);
    if (!length || length > 32700) return 1;
    *wcsrchr(root, L'\\') = 0;
    swprintf(exe, 32768, L"%ls\\runtime\\pythonw.exe", root);
    swprintf(script, 32768, L"%ls\\app\\start.py", root);
    swprintf(args, 65536, L"\"%ls\" -B -X utf8 \"%ls\"", exe, script);
    STARTUPINFOW si = { .cb = sizeof(si) };
    PROCESS_INFORMATION pi = {0};
    if (!CreateProcessW(exe, args, NULL, NULL, FALSE, 0, NULL, root, &si, &pi)) {
        MessageBoxW(NULL, L"Please extract the entire ZIP before launching.", L"Startup error", MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
