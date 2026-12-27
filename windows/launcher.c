#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <strsafe.h>

// GUI-only launcher. Never search PATH for a system Python or invoke a shell.
#define CAP 32768
static WCHAR root[CAP], exe[CAP], script[CAP], command[CAP];

static int problem(const WCHAR *message) {
    MessageBoxW(NULL, message, L"VoiceDubStudio", MB_ICONERROR | MB_OK);
    return 1;
}

int WINAPI wWinMain(HINSTANCE app, HINSTANCE prev, PWSTR args, int show) {
    DWORD length = GetModuleFileNameW(NULL, root, CAP);
    if (!length || length >= CAP) return 1;
    WCHAR *tail = wcsrchr(root, L'\\');
    if (!tail) return 1;
    *tail = 0;
    if (FAILED(StringCchPrintfW(exe, CAP, L"%ls\\runtime\\pythonw.exe", root)) ||
        FAILED(StringCchPrintfW(script, CAP, L"%ls\\app\\portable_boot.py", root)) ||
        FAILED(StringCchPrintfW(command, CAP, L"\"%ls\" -I -B -X utf8 \"%ls\" %ls", exe, script, args))) {
        return problem(L"路径太长，请将整个软件目录移到磁盘根目录后重试。");
    }
    if (GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES ||
        GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        return problem(L"请先将 ZIP 全部解压，再双击 VoiceDubStudio.exe。请保留旁边的 app 和 runtime 文件夹。");
    }
    STARTUPINFOW si = {0};
    PROCESS_INFORMATION pi = {0};
    si.cb = sizeof(si);
    if (!CreateProcessW(exe, command, NULL, NULL, FALSE, 0, NULL, root, &si, &pi)) {
        return problem(L"无法启动内置运行库，请检查是否完整解压并使用 Windows 10 64 位系统。");
    }
    CloseHandle(pi.hThread);
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD result = 1;
    GetExitCodeProcess(pi.hProcess, &result);
    CloseHandle(pi.hProcess);
    if (result != 0 && result != 2 && wcscmp(args, L"--smoke-test") != 0)
        problem(L"程序未能正常运行。请检查解压目录，或查看 %LOCALAPPDATA%\\VoiceDubStudio\\startup.log。");
    return (int)result;
}
