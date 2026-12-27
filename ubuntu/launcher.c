#define _GNU_SOURCE
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* A native desktop executable. Resolve all components relative to this binary,
   even when launched by the file manager from a different working directory. */
int main(int argc, char **argv) {
    char root[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", root, sizeof(root)-1);
    if (n <= 0 || n >= (ssize_t)sizeof(root)-1) return 1;
    root[n] = 0;
    char *tail = strrchr(root, '/');
    if (!tail) return 1;
    *tail = 0;
    char *py = NULL, *script = NULL, *native = NULL;
    if (asprintf(&py, "%s/runtime/bin/python3.12", root) < 0 ||
        asprintf(&script, "%s/app/portable_boot.py", root) < 0 ||
        asprintf(&native, "%s/native", root) < 0) return 1;
    if (access(py, X_OK) != 0 || access(script, R_OK) != 0 || strchr(root, ':')) {
        fputs("请完整解压到主目录并保留执行权限，文件夹路径不能包含冒号。\n", stderr);
        execl("/usr/bin/zenity", "zenity", "--error", "--text",
              "请先将软件包完整解压到主目录，保留执行权限。路径中不能含有英文冒号。", (char *)NULL);
        return 1;
    }
    /* Isolate the shipped interpreter and its child workers, including on
       development workstations with conda/ROS or a different Qt on PATH. */
    unsetenv("PYTHONHOME");
    unsetenv("PYTHONPATH");
    unsetenv("PYTHONUSERBASE");
    unsetenv("QT_PLUGIN_PATH");
    unsetenv("QT_QPA_PLATFORM_PLUGIN_PATH");
    unsetenv("QML2_IMPORT_PATH");
    if (setenv("PYTHONNOUSERSITE", "1", 1) || setenv("LD_LIBRARY_PATH", native, 1))
        return 1;
    char **args = calloc((size_t)argc + 6, sizeof(char *));
    if (!args) return 1;
    args[0] = py;
    args[1] = "-I";
    args[2] = "-B";
    args[3] = "-X";
    args[4] = "utf8";
    args[5] = script;
    for (int i = 1; i < argc; ++i) args[i+5] = argv[i];
    execv(py, args);
    perror("VoiceDubStudio");
    return 1;
}
