#include <stdio.h>
#include <string.h>

#include "ebml2/ebml.h"
#include "ebml2/ebml_classes.h"
#include <corec/helpers/date/date.h>
#include <corec/helpers/parser/parser.h>

#include "probe_protocol.h"

static int run_coded_size(const probe_req *req)
{
    uint8_t value = EBML_CodedSizeLength(
        (filepos_t)probe_arg_int(req, 0),
        (uint8_t)probe_arg_int(req, 1),
        (bool_t)probe_arg_int(req, 2));
    printf("{\"result\":%u,\"outputs\":{}}\n", (unsigned)value);
    return 0;
}

static int run_coded_size_signed(const probe_req *req)
{
    uint8_t value = EBML_CodedSizeLengthSigned(
        (filepos_t)probe_arg_int(req, 0),
        (uint8_t)probe_arg_int(req, 1));
    printf("{\"result\":%u,\"outputs\":{}}\n", (unsigned)value);
    return 0;
}

static int run_coded_value(const probe_req *req)
{
    uint8_t raw[8];
    size_t coded = (size_t)probe_arg_int(req, 1);
    uint8_t written;
    size_t index;
    if (coded < 1u || coded > sizeof(raw)) {
        fprintf(stderr, "ebml2_probe: coded size must be 1..8\n");
        return 1;
    }
    memset(raw, 0, sizeof(raw));
    written = EBML_CodedValueLength(
        (filepos_t)probe_arg_int(req, 0),
        coded,
        raw,
        (bool_t)probe_arg_int(req, 2));
    printf("{\"result\":%u,\"outputs\":{\"hex\":\"", (unsigned)written);
    for (index = 0; index < written && index < sizeof(raw); ++index)
        printf("%02x", raw[index]);
    fputs("\"}}\n", stdout);
    return 0;
}

static int run_date_to_string(const probe_req *req)
{
    parsercontext ctx;
    ebml_element *element;
    datetime_t back = 0;
    int64_t nanos = 0;
    int err;
    char text[64];
    datepack_t packed;
    static const ebml_context date_ctx = {
        FOURCC('D', 'A', 'T', 'E'), EBML_DATE_CLASS, 0, 0, "Date", NULL, NULL};

    text[0] = 0;
    ParserContext_Init(&ctx, NULL, NULL, NULL);
    EBML_Init(&ctx);
    element = EBML_ElementCreate(&ctx, &date_ctx, 0, EBML_ANY_PROFILE);
    if (element == NULL) {
        ParserContext_Done(&ctx);
        fprintf(stderr, "ebml2_probe: EBML_ElementCreate failed\n");
        return 1;
    }
    err = (int)EBML_DateSetDateTime((ebml_date *)element, (datetime_t)probe_arg_int(req, 0));
    if (err == 0) {
        back = EBML_DateTime((ebml_date *)element);
        nanos = (int64_t)back * 1000000000LL;
        memset(&packed, 0, sizeof(packed));
        if (GetDatePacked(back, &packed, 0)) {
            snprintf(text, sizeof(text), "%04ld-%02ld-%02ldT%02ld:%02ld:%02ldZ",
                     (long)packed.Year, (long)packed.Month, (long)packed.Day,
                     (long)packed.Hour, (long)packed.Minute, (long)packed.Second);
        } else {
            snprintf(text, sizeof(text), "%lld", (long long)back);
        }
    }
    NodeDelete((node *)element);
    ParserContext_Done(&ctx);
    fputs("{\"result\":", stdout);
    probe_json_str(text);
    printf(",\"outputs\":{\"datetime\":%lld,\"nanos\":%lld,\"err\":%d}}\n",
           (long long)back, (long long)nanos, err);
    return 0;
}

int main(void)
{
    probe_req req;
    int code = 0;
    if (probe_read_req(&req) != 0) {
        fprintf(stderr, "ebml2_probe: bad request\n");
        return 1;
    }
    if (strcmp(req.fn, "EBML_CodedSizeLength") == 0)
        code = run_coded_size(&req);
    else if (strcmp(req.fn, "EBML_CodedSizeLengthSigned") == 0)
        code = run_coded_size_signed(&req);
    else if (strcmp(req.fn, "EBML_CodedValueLength") == 0)
        code = run_coded_value(&req);
    else if (strcmp(req.fn, "EBML_DateToString") == 0)
        code = run_date_to_string(&req);
    else {
        fprintf(stderr, "ebml2_probe: unknown function %s\n", req.fn);
        code = 2;
    }
    probe_req_clear(&req);
    return code;
}
