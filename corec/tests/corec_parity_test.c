#include <corec/err.h>
#include <corec/helpers/file/file.h>
#include <corec/helpers/parser/strtypes.h>
#include <corec/portab.h>
#include <corec/str/str.h>

#include <stdio.h>

static int g_failed;

static void expect_int(const char *name, int got, int want)
{
    if (got != want)
    {
        fprintf(stderr, "%s: got %d want %d\n", name, got, want);
        g_failed = 1;
    }
}

static void expect_i64(const char *name, int64_t got, int64_t want)
{
    if (got != want)
    {
        fprintf(stderr, "%s: got %lld want %lld\n", name, (long long)got, (long long)want);
        g_failed = 1;
    }
}

static void expect_str(const char *name, const tchar_t *got, const tchar_t *want)
{
    if (tcscmp(got, want) != 0)
    {
        fprintf(stderr, "%s: string mismatch\n", name);
        g_failed = 1;
    }
}

static void check_split(const char *label, const tchar_t *path, const tchar_t *dir, const tchar_t *name, const tchar_t *ext)
{
    tchar_t got_dir[256];
    tchar_t got_name[256];
    tchar_t got_ext[256];

    got_dir[0] = 0;
    got_name[0] = 0;
    got_ext[0] = 0;
    SplitPath(path, got_dir, 256, got_name, 256, got_ext, 256);
    expect_str(label, got_dir, dir);
    expect_str(label, got_name, name);
    expect_str(label, got_ext, ext);
}

int main(void)
{
    tchar_t buf[32];

    expect_int("ERR_NONE", ERR_NONE, 0);
    expect_int("ERR_END_OF_FILE", ERR_END_OF_FILE, -9);
    expect_int("ERR_READ", ERR_READ, -21);
    expect_i64("INVALID_FILEPOS_T", (int64_t)INVALID_FILEPOS_T, -1);

    expect_int("same Abc/aBc", tcsisame_ascii(T("Abc"), T("aBc")), 1);
    expect_int("same empty", tcsisame_ascii(T(""), T("")), 1);
    expect_int("same mismatch", tcsisame_ascii(T("Abc"), T("abd")), 0);
    expect_int("nicmp prefix", tcsnicmp_ascii(T("abc"), T("abd"), 2), 0);
    expect_int("nicmp third", tcsnicmp_ascii(T("abc"), T("abd"), 3), -1);
    expect_int("nicmp zero", tcsnicmp_ascii(T("a"), T("b"), 0), 0);
    expect_int("nicmp tail", tcsnicmp_ascii(T("ab"), T("a"), 5), 66);
    expect_int("nicmp at", tcsnicmp_ascii(T("@"), T("`"), 1), -32);
    expect_int("cmp equal", tcscmp(T("abc"), T("abc")), 0);
#if defined(TARGET_WIN)
    {
        int cmp_lower = tcscmp(T("a"), T("A"));
        int cmp_upper = tcscmp(T("A"), T("a"));
        if (cmp_lower == 0 || cmp_upper == 0 || (cmp_lower > 0) == (cmp_upper > 0))
        {
            fprintf(stderr, "cmp case: expected opposite non-zero signs\n");
            g_failed = 1;
        }
    }
#else
    if (tcscmp(T("a"), T("A")) <= 0)
    {
        fprintf(stderr, "cmp case: expected a positive strcmp result\n");
        g_failed = 1;
    }
#endif

    tcscpy_s(buf, 4, T("hello"));
    expect_str("tcscpy_s", buf, T("hel"));
    tcscpy_s(buf, 8, T("ab"));
    tcscat_s(buf, 6, T("cdef"));
    expect_str("tcscat_s", buf, T("abcde"));

    expect_int("int space", StringToInt(T("  -12"), -1), -12);
    expect_int("int hex", StringToInt(T("0x10"), -1), 16);
    expect_int("int 0X is decimal", StringToInt(T("0X10"), -1), 0);
    expect_int("int no octal", StringToInt(T("010"), -1), 10);
    expect_int("int junk", StringToInt(T("12abc"), 0), 12);
    expect_int("int plus", StringToInt(T("+42"), 0), 0);
    expect_int("int empty", StringToInt(T(""), 0), 0);
    expect_i64("int64", StringToInt64(T("0x0000000100000002")), (int64_t)4294967298LL);
    expect_i64("int64 bad", StringToInt64(T("nope")), 0);

    check_split("slash", T("dir/file.mkv"), T("dir"), T("file"), T("mkv"));
    check_split("bare", T("file.mkv"), T(""), T("file"), T("mkv"));
    check_split("dots", T("dir/sub/my.movie.mkv"), T("dir/sub"), T("my.movie"), T("mkv"));
    check_split("noext", T("dir/noext"), T("dir"), T("noext"), T(""));
    check_split("back", T("dir\\file.mkv"), T("dir"), T("file"), T("mkv"));
    check_split("dotfile", T(".mkv"), T(""), T(""), T("mkv"));
    check_split("http", T("http://host/dir/file.mkv"), T("http://host/dir"), T("file"), T("mkv"));

    tcscpy_s(buf, 32, T("dir"));
    AddPathDelimiter(buf, 32);
#if defined(TARGET_WIN)
    expect_str("delim", buf, T("dir\\"));
#else
    expect_str("delim", buf, T("dir/"));
#endif
    buf[0] = 0;
    AddPathDelimiter(buf, 32);
#if defined(TARGET_WIN)
    expect_str("delim empty", buf, T("\\"));
#else
    expect_str("delim empty", buf, T("/"));
#endif

    if (g_failed)
        return 1;
    printf("corec_parity_test passed\n");
    return 0;
}
