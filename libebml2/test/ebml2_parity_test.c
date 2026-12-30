/*
 * Issue #10: lock libebml2 vint, ID, void, CRC-32, and EBML head bytes.
 * The Blood port in blood-ebml2/ is checked against these C results.
 */
#include <stdio.h>
#include <stdint.h>
#include <string.h>

#include "ebml2/ebml.h"
#include "ebmlcrc.h"
#include <corec/helpers/parser/parser.h>
#include <corec/helpers/file/streams.h>

static int g_failed;

static void expect_i64(const char *name, long long got, long long want)
{
    if (got != want)
    {
        fprintf(stderr, "%s: got %lld want %lld\n", name, got, want);
        g_failed = 1;
    }
}

static void expect_u32(const char *name, unsigned long got, unsigned long want)
{
    if (got != want)
    {
        fprintf(stderr, "%s: got 0x%lx want 0x%lx\n", name, got, want);
        g_failed = 1;
    }
}

static filepos_t read_size(const uint8_t *buf, size_t len, size_t *width, filepos_t *unknown)
{
    size_t n = len;
    filepos_t value = EBML_ReadCodedSizeValue(buf, &n, unknown);
    *width = n;
    return value;
}

static filepos_t read_size_signed(const uint8_t *buf, size_t len, size_t *width, filepos_t *unknown)
{
    size_t n = len;
    filepos_t value = EBML_ReadCodedSizeSignedValue(buf, &n, unknown);
    *width = n;
    return value;
}

static void check_vint_widths(void)
{
    size_t width = 0;
    filepos_t unknown = 0;
    filepos_t value;
    uint8_t buf[8];
    uint8_t width2[2];
    unsigned i;

    /* Size 0 is 0x80. It is not the unknown-size marker 0xFF. */
    buf[0] = 0x80;
    value = read_size(buf, 1, &width, &unknown);
    expect_i64("vint1 value", (long long)value, 0);
    expect_i64("vint1 width", (long long)width, 1);
    expect_i64("vint1 unknown marker", (long long)unknown, 0x7F);
    expect_i64("vint1 is known", (long long)(value == unknown), 0);

    buf[0] = 0xFF;
    value = read_size(buf, 1, &width, &unknown);
    expect_i64("vint1 unknown value", (long long)value, 0x7F);
    expect_i64("vint1 unknown width", (long long)width, 1);
    expect_i64("vint1 is unknown", (long long)(value == unknown), 1);

    /* 300 is 0x41 0x2C. Width-2 unknown is 0x7F 0xFF (16383), not size 0. */
    width2[0] = 0x41;
    width2[1] = 0x2C;
    value = read_size(width2, 2, &width, &unknown);
    expect_i64("vint2 300", (long long)value, 300);
    expect_i64("vint2 width", (long long)width, 2);
    expect_i64("vint2 known", (long long)(value == unknown), 0);

    width2[0] = 0x7F;
    width2[1] = 0xFF;
    value = read_size(width2, 2, &width, &unknown);
    expect_i64("vint2 unknown", (long long)value, 0x3FFF);
    expect_i64("vint2 unknown flag", (long long)(value == unknown), 1);
    expect_i64("vint2 unknown width", (long long)width, 2);

    memset(buf, 0, sizeof(buf));
    buf[0] = 0x01;
    value = read_size(buf, 8, &width, &unknown);
    expect_i64("vint8 zero", (long long)value, 0);
    expect_i64("vint8 width", (long long)width, 8);
    expect_i64("vint8 known", (long long)(value == unknown), 0);

    buf[0] = 0x01;
    for (i = 1; i < 8; ++i)
        buf[i] = 0xFF;
    value = read_size(buf, 8, &width, &unknown);
    expect_i64("vint8 unknown", (long long)value, (long long)unknown);
    expect_i64("vint8 unknown width", (long long)width, 8);
    expect_i64("vint8 unknown magnitude", (long long)value, (long long)((1ULL << 56) - 1));
}

static void check_truncated(void)
{
    size_t width = 99;
    filepos_t unknown = 0;
    filepos_t value;
    uint8_t short_width2[1];
    uint8_t zeros[2];
    uint8_t short_width8[7];
    unsigned i;

    short_width2[0] = 0x40;
    value = read_size(short_width2, 1, &width, &unknown);
    expect_i64("trunc width2 value", (long long)value, 0);
    expect_i64("trunc width2 width", (long long)width, 0);

    zeros[0] = 0x00;
    zeros[1] = 0x80;
    value = read_size(zeros, 2, &width, &unknown);
    expect_i64("reject 0x00 value", (long long)value, 0);
    expect_i64("reject 0x00 width", (long long)width, 0);

    short_width8[0] = 0x01;
    for (i = 1; i < 7; ++i)
        short_width8[i] = 0xFF;
    value = read_size(short_width8, 7, &width, &unknown);
    expect_i64("trunc width8 value", (long long)value, 0);
    expect_i64("trunc width8 width", (long long)width, 0);
}

static void check_signed(void)
{
    size_t width = 0;
    filepos_t unknown = 0;
    filepos_t value;
    uint8_t raw[8];
    uint8_t one = 0xBF;
    uint8_t neg = 0x80;
    int coded;

    /* Width 1: 0xBF is unsigned 63, signed 0. 0x80 is signed -63. */
    value = read_size_signed(&one, 1, &width, &unknown);
    expect_i64("signed1 zero", (long long)value, 0);
    expect_i64("signed1 width", (long long)width, 1);

    value = read_size_signed(&neg, 1, &width, &unknown);
    expect_i64("signed1 min", (long long)value, -63);
    expect_i64("signed1 min width", (long long)width, 1);

    /* Width 1 writer adds 63. Wider canonical zeros use that width's bias. */
    coded = 1;
    expect_i64("signed coded len 1", EBML_CodedValueLengthSigned(0, 1, raw), coded);
    expect_i64("signed coded 0 byte", raw[0], 0xBF);
    value = read_size_signed(raw, 1, &width, &unknown);
    expect_i64("signed roundtrip 1", (long long)value, 0);

    raw[0] = 0x5F;
    raw[1] = 0xFF;
    value = read_size_signed(raw, 2, &width, &unknown);
    expect_i64("signed width2 zero", (long long)value, 0);
    expect_i64("signed width 2", (long long)width, 2);

    raw[0] = 0x2F;
    raw[1] = 0xFF;
    raw[2] = 0xFF;
    value = read_size_signed(raw, 3, &width, &unknown);
    expect_i64("signed width3 zero", (long long)value, 0);
    expect_i64("signed width 3", (long long)width, 3);

    raw[0] = 0x17;
    raw[1] = 0xFF;
    raw[2] = 0xFF;
    raw[3] = 0xFF;
    value = read_size_signed(raw, 4, &width, &unknown);
    expect_i64("signed width4 zero", (long long)value, 0);
    expect_i64("signed width 4", (long long)width, 4);

    /* Widths 5..8 are not biased. */
    expect_i64("unsigned coded len 5", EBML_CodedValueLength(1, 5, raw, 1), 5);
    value = read_size_signed(raw, 5, &width, &unknown);
    expect_i64("signed width5 no bias", (long long)value, 1);
    expect_i64("signed width5", (long long)width, 5);
}

static void check_coded_size_length(void)
{
    expect_i64("len 126", EBML_CodedSizeLength(126, 0, 1), 1);
    expect_i64("len 127", EBML_CodedSizeLength(127, 0, 1), 2);
    expect_i64("len 16382", EBML_CodedSizeLength(16382, 0, 1), 2);
    expect_i64("len 16383", EBML_CodedSizeLength(16383, 0, 1), 3);
    expect_i64("len 2097150", EBML_CodedSizeLength(2097150, 0, 1), 3);
    expect_i64("len 2097151", EBML_CodedSizeLength(2097151, 0, 1), 4);
    expect_i64("len 268435454", EBML_CodedSizeLength(268435454, 0, 1), 4);
    expect_i64("len 268435455", EBML_CodedSizeLength(268435455, 0, 1), 5);
    expect_i64("len above 28 bits", EBML_CodedSizeLength(268435456, 0, 1), 5);
    expect_i64("len auto cap", EBML_CodedSizeLength((filepos_t)1 << 32, 0, 1), 5);
    expect_i64("len forced 8", EBML_CodedSizeLength(0, 8, 1), 8);
    expect_i64("len min ignored", EBML_CodedSizeLength(127, 1, 1), 2);
    expect_i64("len infinite", EBML_CodedSizeLength(100000, 0, 0), 1);
    expect_i64("len infinite forced", EBML_CodedSizeLength(100000, 3, 0), 3);

    {
        uint8_t raw[2];
        size_t width = 0;
        filepos_t unknown = 0;
        expect_i64("write 300", EBML_CodedValueLength(300, 2, raw, 1), 2);
        expect_i64("write 300 b0", raw[0], 0x41);
        expect_i64("write 300 b1", raw[1], 0x2C);
        expect_i64("read back 300", (long long)read_size(raw, 2, &width, &unknown), 300);
        expect_i64("write unknown", EBML_CodedValueLength(0, 1, raw, 0), 1);
        expect_i64("write unknown byte", raw[0], 0xFF);
    }
}

static void check_ids(void)
{
    uint8_t id1[4];
    uint8_t id4[4];
    uint8_t five[5];
    uint8_t none[1];
    size_t n;

    id1[0] = 0xEC;
    expect_u32("id void", (unsigned long)EBML_BufferToID(id1), 0xECul);

    id4[0] = 0x42;
    id4[1] = 0x86;
    expect_u32("id version", (unsigned long)EBML_BufferToID(id4), 0x4286ul);

    id4[0] = 0x1A;
    id4[1] = 0x45;
    id4[2] = 0xDF;
    id4[3] = 0xA3;
    expect_u32("id head", (unsigned long)EBML_BufferToID(id4), 0x1A45DFA3ul);

    none[0] = 0x00;
    expect_u32("id no marker", (unsigned long)EBML_BufferToID(none), 0ul);
    none[0] = 0x01;
    expect_u32("id width8 marker", (unsigned long)EBML_BufferToID(none), 0ul);

    five[0] = 0x08;
    five[1] = 0x00;
    five[2] = 0x00;
    five[3] = 0x00;
    five[4] = 0x01;
    expect_u32("id five byte", (unsigned long)EBML_BufferToID(five), 0ul);

    n = EBML_FillBufferID(id4, 4, 0x1A45DFA3);
    expect_i64("fill head len", (long long)n, 4);
    expect_u32("fill head", (unsigned long)EBML_BufferToID(id4), 0x1A45DFA3ul);
    n = EBML_FillBufferID(id1, 4, 0xEC);
    expect_i64("fill void len", (long long)n, 1);
    expect_i64("fill void byte", id1[0], 0xEC);
    expect_i64("fill too small", (long long)EBML_FillBufferID(id4, 3, 0x1A45DFA3), 0);
}

static int render_to(parsercontext *ctx, ebml_element *el, uint8_t *buf, size_t cap, filepos_t *rendered)
{
    stream *out;
    err_t err;

    memset(buf, 0, cap);
    out = (stream *)NodeCreate(ctx, MEMSTREAM_CLASS);
    if (out == NULL)
    {
        fprintf(stderr, "memstream create failed\n");
        g_failed = 1;
        return 0;
    }
    Node_Set(out, MEMSTREAM_DATA, buf, cap);
    err = EBML_ElementRender(el, out, 1, 0, 0, EBML_ANY_PROFILE, rendered);
    StreamClose(out);
    if (err != ERR_NONE)
    {
        fprintf(stderr, "render failed %d\n", (int)err);
        g_failed = 1;
        return 0;
    }
    return 1;
}

static void check_void(parsercontext *ctx)
{
    static const filepos_t full[] = {2, 3, 127, 128, 16383, 16384};
    static const filepos_t data[] = {0, 1, 124, 125, 16379, 16380};
    unsigned i;

    for (i = 0; i < sizeof(full) / sizeof(full[0]); ++i)
    {
        ebml_element *elt = EBML_ElementCreate(ctx, EBML_getContextEbmlVoid(), 0, EBML_ANY_PROFILE);
        bool_t ok;
        char name[64];
        if (elt == NULL)
        {
            fprintf(stderr, "void create failed\n");
            g_failed = 1;
            return;
        }
        ok = EBML_VoidSetFullSize(elt, full[i]);
        snprintf(name, sizeof(name), "void %lld ok", (long long)full[i]);
        expect_i64(name, (long long)ok, 1);
        snprintf(name, sizeof(name), "void %lld data", (long long)full[i]);
        expect_i64(name, (long long)EBML_ElementDataSize(elt, 1), (long long)data[i]);
        NodeDelete((node *)elt);
    }
}

static void check_crc(parsercontext *ctx)
{
    static const uint8_t digits[] = "123456789";
    static const uint8_t want_digits[] = {0xBF, 0x84, 0x26, 0x39, 0xF4, 0xCB};
    static const uint8_t want_empty[] = {0xBF, 0x84, 0x00, 0x00, 0x00, 0x00};
    ebml_crc *crc;
    uint8_t buf[16];
    filepos_t rendered = 0;
    unsigned i;

    crc = (ebml_crc *)EBML_ElementCreate(ctx, EBML_getContextEbmlCrc32(), 0, EBML_ANY_PROFILE);
    if (crc == NULL)
    {
        fprintf(stderr, "crc create failed\n");
        g_failed = 1;
        return;
    }
    EBML_CRCAddBuffer(crc, digits, 9);
    EBML_CRCFinalize(crc);
    expect_i64("crc matches digits", (long long)EBML_CRCMatches(crc, digits, 9), 1);
    expect_i64("crc rejects other", (long long)EBML_CRCMatches(crc, "123456780", 9), 0);
    if (render_to(ctx, (ebml_element *)crc, buf, sizeof(buf), &rendered))
    {
        expect_i64("crc digits len", (long long)rendered, 6);
        for (i = 0; i < 6; ++i)
        {
            if (buf[i] != want_digits[i])
            {
                fprintf(stderr, "crc digits byte %u: got 0x%02x want 0x%02x\n",
                        i, (unsigned)buf[i], (unsigned)want_digits[i]);
                g_failed = 1;
            }
        }
    }
    NodeDelete((node *)crc);

    crc = (ebml_crc *)EBML_ElementCreate(ctx, EBML_getContextEbmlCrc32(), 0, EBML_ANY_PROFILE);
    if (crc == NULL)
    {
        fprintf(stderr, "crc empty create failed\n");
        g_failed = 1;
        return;
    }
    EBML_CRCFinalize(crc);
    expect_i64("crc matches empty", (long long)EBML_CRCMatches(crc, digits, 0), 1);
    if (render_to(ctx, (ebml_element *)crc, buf, sizeof(buf), &rendered))
    {
        expect_i64("crc empty len", (long long)rendered, 6);
        for (i = 0; i < 6; ++i)
        {
            if (buf[i] != want_empty[i])
            {
                fprintf(stderr, "crc empty byte %u: got 0x%02x want 0x%02x\n",
                        i, (unsigned)buf[i], (unsigned)want_empty[i]);
                g_failed = 1;
            }
        }
    }
    NodeDelete((node *)crc);
}

static void check_head(parsercontext *ctx)
{
    static const uint8_t want[] = {
        0x1A, 0x45, 0xDF, 0xA3, 0xA3,
        0x42, 0x86, 0x81, 0x01,
        0x42, 0xF7, 0x81, 0x01,
        0x42, 0xF2, 0x81, 0x04,
        0x42, 0xF3, 0x81, 0x08,
        0x42, 0x82, 0x88, 0x6D, 0x61, 0x74, 0x72, 0x6F, 0x73, 0x6B, 0x61,
        0x42, 0x87, 0x81, 0x01,
        0x42, 0x85, 0x81, 0x01
    };
    ebml_element *head;
    uint8_t buf[64];
    filepos_t rendered = 0;
    unsigned i;

    head = EBML_ElementCreate(ctx, EBML_getContextHead(), 1, EBML_ANY_PROFILE);
    if (head == NULL)
    {
        fprintf(stderr, "head create failed\n");
        g_failed = 1;
        return;
    }
    if (render_to(ctx, head, buf, sizeof(buf), &rendered))
    {
        expect_i64("head len", (long long)rendered, (long long)sizeof(want));
        if (rendered == (filepos_t)sizeof(want))
        {
            for (i = 0; i < sizeof(want); ++i)
            {
                if (buf[i] != want[i])
                {
                    fprintf(stderr, "head byte %u: got 0x%02x want 0x%02x\n",
                            i, (unsigned)buf[i], (unsigned)want[i]);
                    g_failed = 1;
                }
            }
        }
    }
    NodeDelete((node *)head);
}

int main(void)
{
    parsercontext ctx;

    check_vint_widths();
    check_truncated();
    check_signed();
    check_coded_size_length();
    check_ids();

    ParserContext_Init(&ctx, NULL, NULL, NULL);
    if (EBML_Init(&ctx) != ERR_NONE)
    {
        fprintf(stderr, "EBML_Init failed\n");
        ParserContext_Done(&ctx);
        return 1;
    }
    check_void(&ctx);
    check_crc(&ctx);
    check_head(&ctx);
    ParserContext_Done(&ctx);

    return g_failed ? 1 : 0;
}
