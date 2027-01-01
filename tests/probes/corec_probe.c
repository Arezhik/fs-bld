#include <stdio.h>
#include <string.h>

#include <corec/helpers/file/file.h>
#include <corec/helpers/parser/strtypes.h>
#include <corec/str/str.h>

#include "probe_protocol.h"

#define PROBE_PATH_CHARS 1024

static const char *arg_str(const probe_req *req, int index)
{
    if (index < 0 || index >= req->argc)
        return "";
    if (req->args[index].kind == PROBE_STR && req->args[index].s != NULL)
        return req->args[index].s;
    return "";
}

static int copy_tchar(tchar_t *dst, size_t dst_chars, const char *src)
{
    size_t index = 0;
    if (dst_chars == 0)
        return -1;
    if (sizeof(tchar_t) != 1) {
        fprintf(stderr, "corec_probe: expected a byte tchar_t\n");
        return -1;
    }
    if (src == NULL)
        src = "";
    while (src[index] != 0 && index + 1u < dst_chars) {
        dst[index] = (tchar_t)(unsigned char)src[index];
        index += 1u;
    }
    dst[index] = 0;
    return 0;
}

static int run_string_to_int(const probe_req *req)
{
    tchar_t text[PROBE_PATH_CHARS];
    int value;
    if (copy_tchar(text, PROBE_PATH_CHARS, arg_str(req, 0)) != 0)
        return 1;
    value = StringToInt(text, (int)probe_arg_int(req, 1));
    printf("{\"result\":%d,\"outputs\":{}}\n", value);
    return 0;
}

static int run_string_to_int64(const probe_req *req)
{
    tchar_t text[PROBE_PATH_CHARS];
    int64_t value;
    if (copy_tchar(text, PROBE_PATH_CHARS, arg_str(req, 0)) != 0)
        return 1;
    value = StringToInt64(text);
    printf("{\"result\":%lld,\"outputs\":{}}\n", (long long)value);
    return 0;
}

static int run_split_path(const probe_req *req)
{
    tchar_t path[PROBE_PATH_CHARS];
    tchar_t dir[PROBE_PATH_CHARS];
    tchar_t name[PROBE_PATH_CHARS];
    tchar_t ext[PROBE_PATH_CHARS];
    if (copy_tchar(path, PROBE_PATH_CHARS, arg_str(req, 0)) != 0)
        return 1;
    memset(dir, 0, sizeof(dir));
    memset(name, 0, sizeof(name));
    memset(ext, 0, sizeof(ext));
    SplitPath(path, dir, PROBE_PATH_CHARS, name, PROBE_PATH_CHARS, ext, PROBE_PATH_CHARS);
    fputs("{\"result\":null,\"outputs\":{\"dir\":", stdout);
    probe_json_str((const char *)dir);
    fputs(",\"name\":", stdout);
    probe_json_str((const char *)name);
    fputs(",\"ext\":", stdout);
    probe_json_str((const char *)ext);
    fputs("}}\n", stdout);
    return 0;
}

static int run_add_delimiter(const probe_req *req)
{
    tchar_t path[PROBE_PATH_CHARS];
    if (copy_tchar(path, PROBE_PATH_CHARS, arg_str(req, 0)) != 0)
        return 1;
    AddPathDelimiter(path, PROBE_PATH_CHARS);
    fputs("{\"result\":", stdout);
    probe_json_str((const char *)path);
    fputs(",\"outputs\":{}}\n", stdout);
    return 0;
}

int main(void)
{
    probe_req req;
    int code = 0;
    if (probe_read_req(&req) != 0) {
        fprintf(stderr, "corec_probe: bad request\n");
        return 1;
    }
    if (strcmp(req.fn, "StringToInt") == 0)
        code = run_string_to_int(&req);
    else if (strcmp(req.fn, "StringToInt64") == 0)
        code = run_string_to_int64(&req);
    else if (strcmp(req.fn, "SplitPath") == 0)
        code = run_split_path(&req);
    else if (strcmp(req.fn, "AddPathDelimiter") == 0)
        code = run_add_delimiter(&req);
    else {
        fprintf(stderr, "corec_probe: unknown function %s\n", req.fn);
        code = 2;
    }
    probe_req_clear(&req);
    return code;
}
