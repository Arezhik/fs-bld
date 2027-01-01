#ifndef PROBE_PROTOCOL_H
#define PROBE_PROTOCOL_H

/* Length-prefixed request read by the C probe adapters.
 *   fn\n argc\n
 *   then argc times: i\n <int>\n  |  b\n <0|1>\n  |  s\n <nbytes>\n <bytes>\n
 * The adapter prints one JSON object: {"result": ..., "outputs": {...}}
 * probe_read_req owns arg strings. probe_req_clear frees them.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PROBE_ARGS_MAX 8
#define PROBE_STR_MAX 4096

typedef enum probe_kind {
    PROBE_NONE = 0,
    PROBE_STR,
    PROBE_INT,
    PROBE_BOOL
} probe_kind;

typedef struct probe_arg {
    probe_kind kind;
    int64_t i;
    char *s;
} probe_arg;

typedef struct probe_req {
    char fn[128];
    int argc;
    probe_arg args[PROBE_ARGS_MAX];
} probe_req;

static void probe_req_clear(probe_req *req)
{
    int index;
    if (req == NULL)
        return;
    for (index = 0; index < req->argc; ++index)
        free(req->args[index].s);
    memset(req, 0, sizeof(*req));
}

static int probe_read_line(char *buf, size_t cap)
{
    size_t len;
    if (cap == 0 || fgets(buf, (int)cap, stdin) == NULL)
        return -1;
    len = strlen(buf);
    if (len > 0 && buf[len - 1] == '\n')
        buf[--len] = 0;
    if (len > 0 && buf[len - 1] == '\r')
        buf[--len] = 0;
    return 0;
}

static int probe_read_req(probe_req *req)
{
    char line[64];
    char kind[16];
    int argc;
    int index;

    memset(req, 0, sizeof(*req));
    if (probe_read_line(req->fn, sizeof(req->fn)) != 0)
        return -1;
    if (probe_read_line(line, sizeof(line)) != 0)
        return -1;
    argc = atoi(line);
    if (argc < 0 || argc > PROBE_ARGS_MAX)
        return -1;
    for (index = 0; index < argc; ++index) {
        if (probe_read_line(kind, sizeof(kind)) != 0) {
            probe_req_clear(req);
            return -1;
        }
        if (strcmp(kind, "i") == 0 || strcmp(kind, "b") == 0) {
            if (probe_read_line(line, sizeof(line)) != 0) {
                probe_req_clear(req);
                return -1;
            }
            req->args[index].kind = (kind[0] == 'b') ? PROBE_BOOL : PROBE_INT;
            req->args[index].i = strtoll(line, NULL, 10);
        } else if (strcmp(kind, "s") == 0) {
            long len;
            char *text;
            int ch;
            if (probe_read_line(line, sizeof(line)) != 0) {
                probe_req_clear(req);
                return -1;
            }
            len = strtol(line, NULL, 10);
            if (len < 0 || len > PROBE_STR_MAX) {
                probe_req_clear(req);
                return -1;
            }
            text = (char *)malloc((size_t)len + 1u);
            if (text == NULL) {
                probe_req_clear(req);
                return -1;
            }
            if (len > 0 && fread(text, 1, (size_t)len, stdin) != (size_t)len) {
                free(text);
                probe_req_clear(req);
                return -1;
            }
            text[len] = 0;
            ch = fgetc(stdin);
            if (ch != '\n' && ch != EOF) {
                free(text);
                probe_req_clear(req);
                return -1;
            }
            req->args[index].kind = PROBE_STR;
            req->args[index].s = text;
        } else {
            probe_req_clear(req);
            return -1;
        }
        req->argc = index + 1;
    }
    return 0;
}

static int64_t probe_arg_int(const probe_req *req, int index)
{
    if (index < 0 || index >= req->argc)
        return 0;
    if (req->args[index].kind == PROBE_INT || req->args[index].kind == PROBE_BOOL)
        return req->args[index].i;
    if (req->args[index].kind == PROBE_STR && req->args[index].s != NULL)
        return strtoll(req->args[index].s, NULL, 10);
    return 0;
}

static void probe_json_str(const char *text)
{
    const unsigned char *cursor;
    fputc('"', stdout);
    if (text == NULL)
        text = "";
    for (cursor = (const unsigned char *)text; *cursor != 0; ++cursor) {
        if (*cursor == '"' || *cursor == '\\') {
            fputc('\\', stdout);
            fputc((int)*cursor, stdout);
        } else if (*cursor == '\n') {
            fputs("\\n", stdout);
        } else if (*cursor == '\r') {
            fputs("\\r", stdout);
        } else if (*cursor < 0x20u) {
            fprintf(stdout, "\\u%04x", (unsigned)*cursor);
        } else {
            fputc((int)*cursor, stdout);
        }
    }
    fputc('"', stdout);
}

#endif
