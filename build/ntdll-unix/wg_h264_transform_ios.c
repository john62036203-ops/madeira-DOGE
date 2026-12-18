/* winegstreamer's H.264 decoder transform on the platform decoder.
 *                                                        (madeira-doge)
 *
 * #included by winegstreamer_unixlib_ios.c, after its Wine headers and the
 * wg_parser core; it is not a translation unit of its own.
 *
 * WHY
 * ---
 * A game that plays its movies through Media Foundation's source reader gets
 * them from the wg_parser side (wg_parser_av_ios.c).  A game that brings its
 * own demuxer instead creates the H.264 decoder MFT itself
 * (CLSID_MSH264DecoderMFT, msmpeg2vdec.dll -> winegstreamer's
 * h264_decoder_create) and feeds it an Annex B byte stream.  That path is a
 * wg_transform, and this port's wg_transform was WMA only, so
 * h264_decoder_create failed its support check ("GStreamer doesn't support
 * H.264 decoding"), CoCreateInstance returned nothing, and BLEACH Rebirth of
 * Souls called ProcessMessage on the null pointer (log of 2026-12-18 10:58,
 * build 915, c0000005 at exe+0xdb0ccf).
 *
 * OPT-IN: env.MADEIRA_WG_H264 = 1.  Anything else refuses the transform
 * exactly as before, so a game that had learned to live without the decoder
 * is not changed by this file.
 *
 * WHAT IT DOES
 * ------------
 * create         H.264 (or H264_ES) in, NV12 / I420 / IYUV / YV12 / YUY2 out.
 * push_data      splits the input into NAL units.  A sample with a time is
 *                whole pictures (Annex B start codes; one with none is tried
 *                as 4-byte length-prefixed).  A sample without a time is a
 *                piece of the byte stream: NAL units may span samples.  Keeps
 *                the SPS and PPS, groups slices into access units and hands
 *                each to the wg_parser core's video backend (VideoToolbox,
 *                wg_parser_apple_ios.c) as length-prefixed NALs with an avcC
 *                built from the parameter sets.  Decoding is synchronous.
 * read_data      returns pictures in presentation order.  The first picture
 *                (and any change of size) is announced first, as the Windows
 *                decoder does, with MF_E_TRANSFORM_STREAM_CHANGE and a type
 *                whose frame size is rounded up to the plane alignment the
 *                caller asked for (16) with the real size as the aperture.
 *
 * Reordering: the backend emits in decode order.  Pictures are sorted by the
 * sample time they were pushed with, and held back by a depth taken from the
 * SPS (0 for baseline, POC type 2 or a single reference frame; otherwise 2),
 * raised when a picture still arrives behind one already delivered.  A stream
 * pushed without sample times is delivered in decode order.
 *
 * Log tag: [wg-h264].
 */

extern const struct mav_video_backend mav_apple_video_backend;

#define MADEIRA_WG_H264_MAGIC   0x34363248  /* 'H264' */
#define H264_MAX_PPS            32
#define H264_QUEUE_CAP          24          /* decoded pictures held, at most */
#define H264_ACCEPT_MAX         12          /* push_data refuses input beyond this many */
#define H264_MAX_LOGS           160

static unsigned int h264_log_count;
#define H264_LOG( fmt, ... )                                                              \
    do {                                                                                  \
        unsigned int _n = __atomic_add_fetch( &h264_log_count, 1, __ATOMIC_RELAXED );     \
        if (_n <= H264_MAX_LOGS) dprintf( 2, "[wg-h264] " fmt, ## __VA_ARGS__ );         \
        else if (_n == H264_MAX_LOGS + 1)                                                 \
            dprintf( 2, "[wg-h264] further lines suppressed after %u\n", H264_MAX_LOGS ); \
    } while (0)

static const GUID madeira_MFMediaType_Video =
    { 0x73646976, 0x0000, 0x0010, { 0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71 } };
static const GUID madeira_MFVideoFormat_H264_ES =
    { 0x3f40f4f0, 0x5622, 0x4ff8, { 0xb6, 0xd8, 0xa1, 0x7a, 0x58, 0x4b, 0xee, 0x5e } };

#define H264_FOURCC( a, b, c, d ) ((UINT32)(a) | ((UINT32)(b) << 8) | ((UINT32)(c) << 16) | ((UINT32)(d) << 24))
#define H264_FCC_H264 H264_FOURCC( 'H', '2', '6', '4' )
#define H264_FCC_NV12 H264_FOURCC( 'N', 'V', '1', '2' )
#define H264_FCC_I420 H264_FOURCC( 'I', '4', '2', '0' )
#define H264_FCC_IYUV H264_FOURCC( 'I', 'Y', 'U', 'V' )
#define H264_FCC_YV12 H264_FOURCC( 'Y', 'V', '1', '2' )
#define H264_FCC_YUY2 H264_FOURCC( 'Y', 'U', 'Y', '2' )

struct h264_frame
{
    void *handle;               /* the backend's picture */
    int64_t pts;                /* 100 ns, INT64_MIN: none */
    uint64_t duration;
    int has_duration, key;
};

struct h264_pps
{
    uint8_t *data;
    uint32_t size;
    unsigned int id;
};

struct h264_transform
{
    UINT32 magic;
    pthread_mutex_t lock;
    const struct mav_video_backend *vb;
    struct wg_transform_attrs attrs;

    /* the output type as created / set / announced */
    MFVIDEOFORMAT out_format;
    UINT32 out_fourcc, out_w, out_h;
    UINT32 ann_w, ann_h;        /* announced (aligned) size, 0: nothing announced yet */
    UINT32 ann_pw, ann_ph;      /* the picture inside it */

    /* parameter sets */
    uint8_t *sps;
    uint32_t sps_size;
    struct h264_pps pps[H264_MAX_PPS];
    unsigned int pps_count;
    int params_dirty;
    uint32_t pic_w, pic_h;
    unsigned int depth;         /* pictures held back for reordering */

    void *dec;

    /* the access unit being collected: 4-byte big-endian length + NAL, repeated */
    uint8_t *au;
    size_t au_len, au_cap;
    int au_has_vcl, au_key;
    int64_t au_pts;
    uint64_t au_duration;
    int au_has_duration;

    /* byte-stream input (samples without a time): the bytes from the start code
     * of the NAL unit still being received */
    uint8_t *sb;
    size_t sb_len, sb_cap, sb_scan;

    /* what the emit callback stamps a picture with */
    int cur_key, cur_has_duration;
    uint64_t cur_duration;

    struct h264_frame q[H264_QUEUE_CAP];
    unsigned int q_count;
    int draining, no_pts_seen;
    int64_t last_out_pts;
    int have_last_out;

    unsigned int pushes, units, decoded, delivered, dropped_before_key, errors, overflow;
};

static struct h264_transform *h264_get( wg_transform_t handle )
{
    struct h264_transform *t = (struct h264_transform *)(UINT_PTR)handle;

    if (!t || t->magic != MADEIRA_WG_H264_MAGIC) return NULL;
    return t;
}

static int h264_enabled(void)
{
    const char *v = getenv( "MADEIRA_WG_H264" );
    return v && v[0] == '1' && !v[1];
}

static const MFVIDEOFORMAT *h264_video_format( const struct wg_media_type *type )
{
    if (!IsEqualGUID( &type->major, &madeira_MFMediaType_Video )) return NULL;
    if (!type->u.video || type->format_size < sizeof(MFVIDEOFORMAT)) return NULL;
    return type->u.video;
}

static BOOL h264_is_input( const struct wg_media_type *type )
{
    const MFVIDEOFORMAT *f = h264_video_format( type );
    UINT tag;

    if (!f) return FALSE;
    if (IsEqualGUID( &f->guidFormat, &madeira_MFVideoFormat_H264_ES )) return TRUE;
    return madeira_subtype_tag( &f->guidFormat, &tag ) && tag == H264_FCC_H264;
}

static UINT32 h264_output_fourcc( const MFVIDEOFORMAT *f )
{
    UINT tag;

    if (!madeira_subtype_tag( &f->guidFormat, &tag )) return 0;
    switch (tag)
    {
    case H264_FCC_NV12: case H264_FCC_I420: case H264_FCC_IYUV: case H264_FCC_YV12: case H264_FCC_YUY2:
        return tag;
    }
    return 0;
}

/* ---- bit reader over an RBSP (emulation prevention bytes already removed) ---- */

struct h264_bits
{
    const uint8_t *p;
    size_t size, pos;           /* in bits */
    int overrun;
};

static unsigned int h264_u( struct h264_bits *b, unsigned int n )
{
    unsigned int v = 0;

    while (n--)
    {
        if (b->pos >= b->size * 8) { b->overrun = 1; return 0; }
        v = (v << 1) | ((b->p[b->pos >> 3] >> (7 - (b->pos & 7))) & 1);
        b->pos++;
    }
    return v;
}

static unsigned int h264_ue( struct h264_bits *b )
{
    unsigned int zeros = 0;

    while (!h264_u( b, 1 ))
    {
        if (b->overrun || ++zeros > 31) { b->overrun = 1; return 0; }
    }
    return zeros ? ((1u << zeros) - 1 + h264_u( b, zeros )) : 0;
}

static int h264_se( struct h264_bits *b )
{
    unsigned int v = h264_ue( b );
    return (v & 1) ? (int)((v + 1) / 2) : -(int)(v / 2);
}

/* NAL payload (after the header byte) -> RBSP.  Returns the RBSP size. */
static size_t h264_unescape( const uint8_t *src, size_t size, uint8_t *dst, size_t max )
{
    size_t i, n = 0;
    unsigned int zeros = 0;

    for (i = 0; i < size && n < max; i++)
    {
        if (zeros >= 2 && src[i] == 3) { zeros = 0; continue; }
        zeros = src[i] ? 0 : zeros + 1;
        dst[n++] = src[i];
    }
    return n;
}

/* Picture size and a reorder depth out of an SPS NAL (header byte included). */
static BOOL h264_parse_sps( const uint8_t *nal, size_t size, uint32_t *width, uint32_t *height,
                            unsigned int *depth )
{
    uint8_t rbsp[256];
    struct h264_bits b = {0};
    unsigned int profile, chroma = 1, poc_type, refs, mbs_w, map_h, frame_mbs_only, i;
    unsigned int crop_l = 0, crop_r = 0, crop_t = 0, crop_b = 0, unit_x, unit_y;
    uint32_t w, h;

    if (size < 5) return FALSE;
    b.p = rbsp;
    b.size = h264_unescape( nal + 1, size - 1, rbsp, sizeof(rbsp) );

    profile = h264_u( &b, 8 );
    h264_u( &b, 16 );           /* constraint flags, level */
    h264_ue( &b );              /* seq_parameter_set_id */
    switch (profile)
    {
    case 100: case 110: case 122: case 244: case 44: case 83: case 86:
    case 118: case 128: case 138: case 139: case 134: case 135:
        chroma = h264_ue( &b );
        if (chroma == 3) h264_u( &b, 1 );
        h264_ue( &b );          /* bit_depth_luma_minus8 */
        h264_ue( &b );          /* bit_depth_chroma_minus8 */
        h264_u( &b, 1 );        /* qpprime_y_zero_transform_bypass_flag */
        if (h264_u( &b, 1 ))    /* seq_scaling_matrix_present_flag */
        {
            unsigned int lists = chroma != 3 ? 8 : 12, j;
            for (i = 0; i < lists && !b.overrun; i++)
            {
                int last = 8, next = 8;
                if (!h264_u( &b, 1 )) continue;
                for (j = 0; j < (i < 6 ? 16u : 64u) && !b.overrun; j++)
                {
                    if (next) next = (last + h264_se( &b ) + 256) % 256;
                    if (next) last = next;
                }
            }
        }
        break;
    }
    h264_ue( &b );              /* log2_max_frame_num_minus4 */
    poc_type = h264_ue( &b );
    if (poc_type == 0) h264_ue( &b );
    else if (poc_type == 1)
    {
        unsigned int cycle;
        h264_u( &b, 1 );
        h264_se( &b );
        h264_se( &b );
        cycle = h264_ue( &b );
        for (i = 0; i < cycle && i < 256 && !b.overrun; i++) h264_se( &b );
    }
    refs = h264_ue( &b );
    h264_u( &b, 1 );            /* gaps_in_frame_num_value_allowed_flag */
    mbs_w = h264_ue( &b ) + 1;
    map_h = h264_ue( &b ) + 1;
    frame_mbs_only = h264_u( &b, 1 );
    if (!frame_mbs_only) h264_u( &b, 1 );
    h264_u( &b, 1 );            /* direct_8x8_inference_flag */
    if (h264_u( &b, 1 ))
    {
        crop_l = h264_ue( &b );
        crop_r = h264_ue( &b );
        crop_t = h264_ue( &b );
        crop_b = h264_ue( &b );
    }
    if (b.overrun || mbs_w > 1024 || map_h > 1024) return FALSE;

    unit_x = (chroma == 1 || chroma == 2) ? 2 : 1;
    unit_y = (chroma == 1 ? 2 : 1) * (2 - frame_mbs_only);
    w = mbs_w * 16;
    h = map_h * 16 * (2 - frame_mbs_only);
    if ((crop_l + crop_r) * unit_x >= w || (crop_t + crop_b) * unit_y >= h) return FALSE;
    *width = w - (crop_l + crop_r) * unit_x;
    *height = h - (crop_t + crop_b) * unit_y;
    *depth = (profile == 66 || poc_type == 2 || refs < 2) ? 0 : 2;
    return TRUE;
}

static unsigned int h264_pps_id( const uint8_t *nal, size_t size )
{
    uint8_t rbsp[16];
    struct h264_bits b = {0};

    b.p = rbsp;
    b.size = h264_unescape( nal + 1, size - 1, rbsp, sizeof(rbsp) );
    return h264_ue( &b );
}

/* ---- the picture queue ---- */

static void h264_release_queue( struct h264_transform *t )
{
    unsigned int i;

    for (i = 0; i < t->q_count; i++) t->vb->release( t->q[i].handle );
    t->q_count = 0;
}

/* The backend's emit callback.  It runs while the pushing thread waits inside
 * decode() with the lock held, so it takes no lock of its own. */
static void h264_emit( void *ctx, void *frame, int64_t pts, int64_t duration )
{
    struct h264_transform *t = ctx;
    unsigned int i;

    (void)duration;
    t->decoded++;
    if (t->q_count == H264_QUEUE_CAP)
    {
        /* The caller pushed past a refusal and never read: the oldest picture goes. */
        t->vb->release( t->q[0].handle );
        memmove( t->q, t->q + 1, (t->q_count - 1) * sizeof(*t->q) );
        t->q_count--;
        if (!t->overflow++) H264_LOG( "transform %p: picture queue full, dropping the oldest\n", t );
    }
    i = t->q_count;
    if (pts != INT64_MIN)
    {
        while (i > 0 && t->q[i - 1].pts != INT64_MIN && t->q[i - 1].pts > pts)
        {
            t->q[i] = t->q[i - 1];
            i--;
        }
        /* A picture behind one already delivered: the stream reorders deeper than assumed. */
        if (t->have_last_out && pts < t->last_out_pts && t->depth < 8)
        {
            t->depth++;
            H264_LOG( "transform %p: picture arrived behind one already delivered, reorder depth now %u\n",
                      t, t->depth );
        }
    }
    else t->no_pts_seen = 1;
    t->q[i].handle = frame;
    t->q[i].pts = pts;
    t->q[i].duration = t->cur_duration;
    t->q[i].has_duration = t->cur_has_duration;
    t->q[i].key = t->cur_key;
    t->q_count++;
}

/* ---- parameter sets and access units ---- */

static void h264_close_decoder( struct h264_transform *t )
{
    if (t->dec) t->vb->close( t->dec );
    t->dec = NULL;
}

static BOOL h264_open_decoder( struct h264_transform *t )
{
    uint8_t *avcc, *p;
    size_t size = 7;
    unsigned int i;
    char why[160] = "";

    if (!t->sps || !t->pps_count) return FALSE;
    size += 2 + t->sps_size;
    for (i = 0; i < t->pps_count; i++) size += 2 + t->pps[i].size;
    if (!(avcc = malloc( size ))) return FALSE;
    p = avcc;
    *p++ = 1;
    *p++ = t->sps[1];
    *p++ = t->sps[2];
    *p++ = t->sps[3];
    *p++ = 0xff;                /* 4-byte NAL lengths */
    *p++ = 0xe0 | 1;
    *p++ = t->sps_size >> 8;
    *p++ = t->sps_size & 0xff;
    memcpy( p, t->sps, t->sps_size );
    p += t->sps_size;
    *p++ = t->pps_count;
    for (i = 0; i < t->pps_count; i++)
    {
        *p++ = t->pps[i].size >> 8;
        *p++ = t->pps[i].size & 0xff;
        memcpy( p, t->pps[i].data, t->pps[i].size );
        p += t->pps[i].size;
    }

    h264_close_decoder( t );
    t->dec = t->vb->open( MAV_BACKEND_H264, avcc, (uint32_t)size, t->pic_w, t->pic_h, why, sizeof(why) );
    free( avcc );
    t->params_dirty = 0;
    if (!t->dec)
    {
        H264_LOG( "transform %p: %s decoder did not open for %ux%u (%u PPS): %s\n", t,
                  t->vb->name ? t->vb->name : "video", (unsigned)t->pic_w, (unsigned)t->pic_h,
                  t->pps_count, why );
        return FALSE;
    }
    H264_LOG( "transform %p: %s decoder open, %ux%u profile %u level %u, %u PPS, reorder depth %u\n", t,
              t->vb->name ? t->vb->name : "video", (unsigned)t->pic_w, (unsigned)t->pic_h,
              t->sps[1], t->sps[3], t->pps_count, t->depth );
    return TRUE;
}

static void h264_finish_unit( struct h264_transform *t )
{
    int err;

    if (!t->au_has_vcl) goto done;
    t->units++;
    if ((!t->dec || t->params_dirty) && (t->au_key || (!t->dec && t->dropped_before_key >= 60)))
        h264_open_decoder( t );
    if (!t->dec)
    {
        t->dropped_before_key++;
        goto done;
    }
    t->cur_key = t->au_key;
    t->cur_duration = t->au_duration;
    t->cur_has_duration = t->au_has_duration;
    err = t->vb->decode( t->dec, t->au, (uint32_t)t->au_len, t->au_pts,
                         t->au_has_duration ? (int64_t)t->au_duration : INT64_MIN,
                         t->au_key, h264_emit, t );
    if (err < 0 && t->errors++ < 8)
        H264_LOG( "transform %p: access unit %u (%zu bytes%s) did not decode (%d)\n", t, t->units,
                  t->au_len, t->au_key ? ", key" : "", err );
done:
    t->au_len = 0;
    t->au_has_vcl = t->au_key = 0;
    /* a second access unit out of the same sample has no time of its own */
    t->au_pts = INT64_MIN;
    t->au_has_duration = 0;
}

static BOOL h264_append_nal( struct h264_transform *t, const uint8_t *nal, size_t size )
{
    if (t->au_len + 4 + size > t->au_cap)
    {
        size_t cap = t->au_cap ? t->au_cap : 65536;
        uint8_t *grown;
        while (cap < t->au_len + 4 + size) cap *= 2;
        if (!(grown = realloc( t->au, cap ))) return FALSE;
        t->au = grown;
        t->au_cap = cap;
    }
    t->au[t->au_len++] = (uint8_t)(size >> 24);
    t->au[t->au_len++] = (uint8_t)(size >> 16);
    t->au[t->au_len++] = (uint8_t)(size >> 8);
    t->au[t->au_len++] = (uint8_t)size;
    memcpy( t->au + t->au_len, nal, size );
    t->au_len += size;
    return TRUE;
}

static void h264_nal( struct h264_transform *t, const uint8_t *nal, size_t size )
{
    unsigned int type, i;

    /* trailing_zero_8bits belong to the byte stream, not to the NAL */
    while (size && !nal[size - 1]) size--;
    if (!size) return;
    type = nal[0] & 0x1f;

    switch (type)
    {
    case 7:     /* SPS */
        if (t->au_has_vcl) h264_finish_unit( t );
        if (size < 5 || size > 0xffff) break;
        if (!t->sps || t->sps_size != size || memcmp( t->sps, nal, size ))
        {
            uint32_t w = 0, h = 0;
            unsigned int depth = 0;
            uint8_t *copy;

            if (!h264_parse_sps( nal, size, &w, &h, &depth ))
            {
                H264_LOG( "transform %p: SPS of %zu bytes did not parse; ignored\n", t, size );
                break;
            }
            if (!(copy = malloc( size ))) break;
            memcpy( copy, nal, size );
            free( t->sps );
            t->sps = copy;
            t->sps_size = (uint32_t)size;
            t->pic_w = w;
            t->pic_h = h;
            t->depth = t->attrs.low_latency ? 0 : depth;
            t->params_dirty = 1;
        }
        break;

    case 8:     /* PPS */
    {
        unsigned int id;
        uint8_t *copy;

        if (t->au_has_vcl) h264_finish_unit( t );
        if (size < 2 || size > 0xffff) break;
        id = h264_pps_id( nal, size );
        for (i = 0; i < t->pps_count; i++) if (t->pps[i].id == id) break;
        if (i < t->pps_count && t->pps[i].size == size && !memcmp( t->pps[i].data, nal, size )) break;
        if (i == H264_MAX_PPS) break;
        if (!(copy = malloc( size ))) break;
        memcpy( copy, nal, size );
        if (i < t->pps_count) free( t->pps[i].data );
        else t->pps_count++;
        t->pps[i].data = copy;
        t->pps[i].size = (uint32_t)size;
        t->pps[i].id = id;
        t->params_dirty = 1;
        break;
    }

    case 6:     /* SEI */
    case 9:     /* access unit delimiter */
        if (t->au_has_vcl) h264_finish_unit( t );
        break;

    case 1:     /* slice */
    case 5:     /* IDR slice */
        if (size < 2) break;
        /* first_mb_in_slice is ue(v): a leading 1 bit is the value 0, a new picture */
        if (t->au_has_vcl && (nal[1] & 0x80)) h264_finish_unit( t );
        if (!h264_append_nal( t, nal, size )) break;
        t->au_has_vcl = 1;
        if (type == 5) t->au_key = 1;
        break;
    }
}

/* Splits one sample into NAL units.  Returns the number found. */
static unsigned int h264_split( struct h264_transform *t, const uint8_t *data, size_t size )
{
    size_t i = 0, start = (size_t)-1;
    unsigned int count = 0;

    while (i + 3 <= size)
    {
        if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1)
        {
            if (start != (size_t)-1)
            {
                h264_nal( t, data + start, i - start );
                count++;
            }
            start = i + 3;
            i += 3;
        }
        else i++;
    }
    if (start != (size_t)-1)
    {
        if (start < size)
        {
            h264_nal( t, data + start, size - start );
            count++;
        }
        return count;
    }

    /* No start code anywhere: 4-byte length prefixes, if they add up exactly. */
    for (i = 0; i + 4 <= size; )
    {
        size_t len = ((size_t)data[i] << 24) | ((size_t)data[i + 1] << 16) | ((size_t)data[i + 2] << 8) | data[i + 3];
        if (!len || len > size - i - 4) return 0;
        i += 4 + len;
    }
    if (i != size) return 0;
    for (i = 0; i + 4 <= size; )
    {
        size_t len = ((size_t)data[i] << 24) | ((size_t)data[i + 1] << 16) | ((size_t)data[i + 2] << 8) | data[i + 3];
        h264_nal( t, data + i + 4, len );
        count++;
        i += 4 + len;
    }
    return count;
}

/* A caller that feeds the byte stream in arbitrary pieces (BLEACH Rebirth of
 * Souls: 1233-byte samples without a time, log of 2026-12-18 12:41) has NAL
 * units that span samples, so a unit is complete only when the next start
 * code arrives, and a picture only when the next one begins (h264_nal) or at
 * a drain.  Returns the number of NAL units completed. */
static unsigned int h264_stream_push( struct h264_transform *t, const uint8_t *data, size_t size )
{
    size_t base = 0, j;
    unsigned int count = 0;

    if (t->sb_len + size > t->sb_cap)
    {
        size_t cap = t->sb_cap ? t->sb_cap : 262144;
        uint8_t *grown;
        while (cap < t->sb_len + size) cap *= 2;
        if (cap > (64u << 20) || !(grown = realloc( t->sb, cap )))
        {
            /* no start code in 64 MB is not an H.264 byte stream */
            t->sb_len = 0;
            t->sb_scan = 0;
            return 0;
        }
        t->sb = grown;
        t->sb_cap = cap;
    }
    memcpy( t->sb + t->sb_len, data, size );
    t->sb_len += size;

    /* the buffer starts at a start code once the first one has been seen */
    if (t->sb_len >= 3 && !(t->sb[0] == 0 && t->sb[1] == 0 && t->sb[2] == 1))
    {
        for (j = 0; j + 3 <= t->sb_len; j++)
            if (t->sb[j] == 0 && t->sb[j + 1] == 0 && t->sb[j + 2] == 1) break;
        if (j + 3 > t->sb_len) j = t->sb_len - 2;     /* keep what may be half a start code */
        memmove( t->sb, t->sb + j, t->sb_len - j );
        t->sb_len -= j;
        t->sb_scan = 0;
    }
    if (t->sb_len < 3 || !(t->sb[0] == 0 && t->sb[1] == 0 && t->sb[2] == 1)) return 0;

    j = t->sb_scan < 3 ? 3 : t->sb_scan;
    while (j + 3 <= t->sb_len)
    {
        if (t->sb[j] == 0 && t->sb[j + 1] == 0 && t->sb[j + 2] == 1)
        {
            h264_nal( t, t->sb + base + 3, j - (base + 3) );
            count++;
            base = j;
            j += 3;
        }
        else j++;
    }
    if (base)
    {
        memmove( t->sb, t->sb + base, t->sb_len - base );
        t->sb_len -= base;
    }
    /* a start code may straddle this sample and the next */
    t->sb_scan = t->sb_len > 2 ? t->sb_len - 2 : 0;
    return count;
}

/* The end of a byte stream: what is buffered is the last NAL unit. */
static void h264_stream_end( struct h264_transform *t )
{
    if (t->sb_len > 3 && t->sb[0] == 0 && t->sb[1] == 0 && t->sb[2] == 1)
        h264_nal( t, t->sb + 3, t->sb_len - 3 );
    t->sb_len = 0;
    t->sb_scan = 0;
}

/* ---- output ---- */

static void h264_copy_row( uint8_t *dst, const uint8_t *src, size_t have, size_t want, size_t pixel )
{
    size_t n = have < want ? have : want;

    memcpy( dst, src, n * pixel );
    /* past the picture: repeat its last pixel rather than leave a green edge */
    for (; n && n < want; n++) memcpy( dst + n * pixel, dst + (n - 1) * pixel, pixel );
}

/* Bytes one picture takes in the caller's buffer; 0 when the layout is impossible. */
static size_t h264_layout( UINT32 fourcc, UINT32 w, UINT32 h, UINT32 stride, size_t *y_stride )
{
    size_t ys, ch = (h + 1) / 2;

    if (!w || !h) return 0;
    if (fourcc == H264_FCC_YUY2)
    {
        ys = stride ? stride : (size_t)w * 2;
        if (ys < (size_t)w * 2) return 0;
        *y_stride = ys;
        return ys * h;
    }
    ys = stride ? stride : w;
    if (ys < w) return 0;
    *y_stride = ys;
    if (fourcc == H264_FCC_NV12) return ys * h + ys * ch;
    return ys * h + 2 * ((ys + 1) / 2) * ch;
}

static void h264_copy_picture( const struct mav_vplanes *src, uint8_t *dst, UINT32 fourcc,
                               UINT32 w, UINT32 h, size_t ys )
{
    size_t sw = src->width, sh = src->height, scw = (sw + 1) / 2, sch = (sh + 1) / 2;
    size_t cw = ((size_t)w + 1) / 2, ch = ((size_t)h + 1) / 2, cs = (ys + 1) / 2, x, y;

    if (fourcc == H264_FCC_YUY2)
    {
        for (y = 0; y < h; y++)
        {
            const uint8_t *sy = src->y + (size_t)src->y_stride * (y < sh ? y : sh - 1);
            const uint8_t *suv = src->uv + (size_t)src->uv_stride * ((y < sh ? y : sh - 1) / 2);
            uint8_t *d = dst + ys * y;
            for (x = 0; x < w; x++)
            {
                size_t sx = x < sw ? x : sw - 1;
                d[2 * x] = sy[sx];
                d[2 * x + 1] = suv[(sx / 2) * 2 + (x & 1)];
            }
        }
        return;
    }

    for (y = 0; y < h; y++)
        h264_copy_row( dst + ys * y, src->y + (size_t)src->y_stride * (y < sh ? y : sh - 1), sw, w, 1 );
    dst += ys * h;

    if (fourcc == H264_FCC_NV12)
    {
        for (y = 0; y < ch; y++)
            h264_copy_row( dst + ys * y, src->uv + (size_t)src->uv_stride * (y < sch ? y : sch - 1), scw, cw, 2 );
        return;
    }

    {
        uint8_t *u = dst, *v = dst + cs * ch;
        if (fourcc == H264_FCC_YV12) { u = dst + cs * ch; v = dst; }
        for (y = 0; y < ch; y++)
        {
            const uint8_t *s = src->uv + (size_t)src->uv_stride * (y < sch ? y : sch - 1);
            for (x = 0; x < cw; x++)
            {
                size_t sx = x < scw ? x : scw - 1;
                u[cs * y + x] = s[2 * sx];
                v[cs * y + x] = s[2 * sx + 1];
            }
        }
    }
}

/* ---- the transform entries (winegstreamer_unixlib_ios.c dispatches here) ---- */

static NTSTATUS h264_transform_create( struct wg_transform_create_params *params )
{
    const MFVIDEOFORMAT *out = h264_video_format( &params->output_type );
    const struct mav_video_backend *vb = &mav_apple_video_backend;
    struct h264_transform *t;
    UINT32 fourcc;

    params->transform = 0;
    if (!h264_enabled()) return STATUS_NOT_SUPPORTED;
    if (!vb->open || !vb->decode || !vb->map || (vb->supports && !vb->supports( MAV_BACKEND_H264 )))
        return STATUS_NOT_SUPPORTED;
    if (!out || !(fourcc = h264_output_fourcc( out )))
    {
        if (out)
            H264_LOG( "refusing output subtype %08x-%04x-%04x (NV12, I420, IYUV, YV12 and YUY2 are produced)\n",
                      (unsigned)out->guidFormat.Data1, out->guidFormat.Data2, out->guidFormat.Data3 );
        return STATUS_NOT_SUPPORTED;
    }
    if (!(t = calloc( 1, sizeof(*t) ))) return STATUS_NO_MEMORY;
    pthread_mutex_init( &t->lock, NULL );
    t->magic = MADEIRA_WG_H264_MAGIC;
    t->vb = vb;
    t->attrs = params->attrs;
    t->out_format = *out;
    t->out_format.dwSize = sizeof(t->out_format);
    t->out_fourcc = fourcc;
    t->out_w = out->videoInfo.dwWidth;
    t->out_h = out->videoInfo.dwHeight;
    t->au_pts = INT64_MIN;
    params->transform = (wg_transform_t)(UINT_PTR)t;
    H264_LOG( "transform %p created: H.264 -> %.4s %ux%u (plane align %u, format change %d, low latency %d)\n",
              t, (const char *)&t->out_fourcc, (unsigned)t->out_w, (unsigned)t->out_h,
              (unsigned)t->attrs.output_plane_align, (int)t->attrs.allow_format_change, (int)t->attrs.low_latency );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_destroy( struct h264_transform *t )
{
    unsigned int i;

    pthread_mutex_lock( &t->lock );
    H264_LOG( "transform %p destroyed: %u samples, %u access units, %u decoded, %u delivered, %u before the first key picture, %u errors\n",
              t, t->pushes, t->units, t->decoded, t->delivered, t->dropped_before_key, t->errors );
    t->magic = 0;
    h264_release_queue( t );
    h264_close_decoder( t );
    free( t->sps );
    for (i = 0; i < t->pps_count; i++) free( t->pps[i].data );
    free( t->au );
    free( t->sb );
    pthread_mutex_unlock( &t->lock );
    pthread_mutex_destroy( &t->lock );
    free( t );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_push_data( struct h264_transform *t, struct wg_sample *sample,
                                          const void *data, HRESULT *result )
{
    unsigned int nals;

    if (sample->size && !data) return STATUS_INVALID_PARAMETER;
    pthread_mutex_lock( &t->lock );
    if (t->q_count >= H264_ACCEPT_MAX)
    {
        *result = MF_E_NOTACCEPTING;
        pthread_mutex_unlock( &t->lock );
        return STATUS_SUCCESS;
    }
    t->pushes++;
    t->draining = 0;
    t->au_pts = (sample->flags & WG_SAMPLE_FLAG_HAS_PTS) ? sample->pts : INT64_MIN;
    t->au_has_duration = !!(sample->flags & WG_SAMPLE_FLAG_HAS_DURATION);
    t->au_duration = sample->duration;
    if (sample->flags & WG_SAMPLE_FLAG_HAS_PTS)
    {
        /* a sample with a time is whole pictures (MFT_INPUT_STREAM_WHOLE_SAMPLES) */
        if (t->sb_len) h264_stream_end( t );
        nals = h264_split( t, data, sample->size );
        h264_finish_unit( t );
    }
    else nals = h264_stream_push( t, data, sample->size );
    if (t->pushes <= 3)
        H264_LOG( "transform %p: sample %u, %u bytes, %u NAL units, time %s, %u pictures ready\n", t,
                  t->pushes, (unsigned)sample->size, nals,
                  (sample->flags & WG_SAMPLE_FLAG_HAS_PTS) ? "given" : "absent", t->q_count );
    *result = S_OK;
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_read_data( struct h264_transform *t, struct wg_sample *sample,
                                          void *data, HRESULT *result )
{
    struct mav_vplanes planes;
    struct h264_frame f;
    UINT32 align = t->attrs.output_plane_align, aw, ah;
    unsigned int hold;
    size_t need, ys = 0;

    pthread_mutex_lock( &t->lock );
    for (;;)
    {
        hold = (t->draining || t->no_pts_seen) ? 0 : t->depth;
        if (t->q_count <= hold)
        {
            if (!t->q_count) t->draining = 0;
            *result = MF_E_TRANSFORM_NEED_MORE_INPUT;
            pthread_mutex_unlock( &t->lock );
            return STATUS_SUCCESS;
        }
        f = t->q[0];
        memset( &planes, 0, sizeof(planes) );
        /* map() returns 0 when the planes are valid (wg_parser_apple_ios.c vt_map) */
        if (!t->vb->map( f.handle, &planes ))
        {
            if (planes.y && planes.uv && planes.width && planes.height) break;
            if (t->vb->unmap) t->vb->unmap( f.handle );
        }
        /* a picture that cannot be read is skipped, not delivered as garbage */
        if (t->errors++ < 8) H264_LOG( "transform %p: decoded picture could not be mapped; skipped\n", t );
        t->vb->release( f.handle );
        memmove( t->q, t->q + 1, (t->q_count - 1) * sizeof(*t->q) );
        t->q_count--;
    }

    aw = (planes.width + align) & ~align;
    ah = (planes.height + align) & ~align;
    if (t->attrs.allow_format_change && (aw != t->ann_w || ah != t->ann_h))
    {
        /* As the Windows decoder does before its first picture and at every
         * change of size: the caller reads the new type and sets it. */
        t->ann_w = t->out_w = aw;
        t->ann_h = t->out_h = ah;
        t->ann_pw = planes.width;
        t->ann_ph = planes.height;
        if (t->vb->unmap) t->vb->unmap( f.handle );
        H264_LOG( "transform %p: stream format %ux%u (picture %ux%u) announced\n", t,
                  (unsigned)aw, (unsigned)ah, (unsigned)planes.width, (unsigned)planes.height );
        sample->size = 0;
        *result = MF_E_TRANSFORM_STREAM_CHANGE;
        pthread_mutex_unlock( &t->lock );
        return STATUS_SUCCESS;
    }
    if (!t->out_w || !t->out_h)
    {
        t->out_w = aw;
        t->out_h = ah;
    }

    need = h264_layout( t->out_fourcc, t->out_w, t->out_h, sample->stride, &ys );
    if (!need || !data || need > sample->max_size)
    {
        if (t->vb->unmap) t->vb->unmap( f.handle );
        if (t->errors++ < 8)
            H264_LOG( "transform %p: output buffer of %u bytes (stride %u) cannot hold %.4s %ux%u (%zu bytes)\n",
                      t, (unsigned)sample->max_size, (unsigned)sample->stride, (const char *)&t->out_fourcc,
                      (unsigned)t->out_w, (unsigned)t->out_h, need );
        *result = MF_E_BUFFERTOOSMALL;
        pthread_mutex_unlock( &t->lock );
        return STATUS_SUCCESS;
    }

    h264_copy_picture( &planes, data, t->out_fourcc, t->out_w, t->out_h, ys );
    if (t->vb->unmap) t->vb->unmap( f.handle );
    t->vb->release( f.handle );
    memmove( t->q, t->q + 1, (t->q_count - 1) * sizeof(*t->q) );
    t->q_count--;

    sample->size = (UINT32)need;
    sample->flags = 0;
    if (f.pts != INT64_MIN)
    {
        sample->flags |= WG_SAMPLE_FLAG_HAS_PTS;
        sample->pts = f.pts;
        t->last_out_pts = f.pts;
        t->have_last_out = 1;
    }
    if (f.has_duration)
    {
        sample->flags |= WG_SAMPLE_FLAG_HAS_DURATION;
        sample->duration = f.duration;
    }
    if (f.key) sample->flags |= WG_SAMPLE_FLAG_SYNC_POINT;
    if (!t->delivered++)
        H264_LOG( "transform %p: first picture delivered, %.4s %ux%u stride %zu, %zu bytes\n", t,
                  (const char *)&t->out_fourcc, (unsigned)t->out_w, (unsigned)t->out_h, ys, need );
    *result = S_OK;
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_get_output_type( struct h264_transform *t, struct wg_media_type *type )
{
    static const GUID base = { 0x00000000, 0x0000, 0x0010, { 0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71 } };
    MFVIDEOFORMAT *f;

    pthread_mutex_lock( &t->lock );
    type->major = madeira_MFMediaType_Video;
    if (!type->u.format || type->format_size < sizeof(MFVIDEOFORMAT))
    {
        type->format_size = sizeof(MFVIDEOFORMAT);
        pthread_mutex_unlock( &t->lock );
        return STATUS_BUFFER_TOO_SMALL;
    }
    f = type->u.video;
    *f = t->out_format;
    f->dwSize = sizeof(*f);
    f->guidFormat = base;
    f->guidFormat.Data1 = t->out_fourcc;
    f->videoInfo.dwWidth = t->out_w;
    f->videoInfo.dwHeight = t->out_h;
    if (t->ann_w)
    {
        memset( &f->videoInfo.MinimumDisplayAperture, 0, sizeof(f->videoInfo.MinimumDisplayAperture) );
        if (t->ann_pw != t->out_w || t->ann_ph != t->out_h)
        {
            f->videoInfo.MinimumDisplayAperture.Area.cx = t->ann_pw;
            f->videoInfo.MinimumDisplayAperture.Area.cy = t->ann_ph;
        }
        f->videoInfo.GeometricAperture = f->videoInfo.MinimumDisplayAperture;
        f->videoInfo.PanScanAperture = f->videoInfo.MinimumDisplayAperture;
    }
    if (!f->videoInfo.PixelAspectRatio.Numerator || !f->videoInfo.PixelAspectRatio.Denominator)
        f->videoInfo.PixelAspectRatio.Numerator = f->videoInfo.PixelAspectRatio.Denominator = 1;
    type->format_size = sizeof(MFVIDEOFORMAT);
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_set_output_type( struct h264_transform *t, const struct wg_media_type *type )
{
    const MFVIDEOFORMAT *out = h264_video_format( type );
    UINT32 fourcc;

    if (!out || !(fourcc = h264_output_fourcc( out ))) return STATUS_NOT_SUPPORTED;
    pthread_mutex_lock( &t->lock );
    t->out_format = *out;
    t->out_format.dwSize = sizeof(t->out_format);
    t->out_fourcc = fourcc;
    if (out->videoInfo.dwWidth && out->videoInfo.dwHeight)
    {
        t->out_w = out->videoInfo.dwWidth;
        t->out_h = out->videoInfo.dwHeight;
    }
    H264_LOG( "transform %p: output type set to %.4s %ux%u\n", t, (const char *)&t->out_fourcc,
              (unsigned)t->out_w, (unsigned)t->out_h );
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_get_status( struct h264_transform *t, UINT32 *accepts_input )
{
    pthread_mutex_lock( &t->lock );
    *accepts_input = t->q_count < H264_ACCEPT_MAX;
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_drain( struct h264_transform *t )
{
    pthread_mutex_lock( &t->lock );
    h264_stream_end( t );
    h264_finish_unit( t );
    t->draining = 1;
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}

static NTSTATUS h264_transform_flush( struct h264_transform *t )
{
    pthread_mutex_lock( &t->lock );
    t->au_len = 0;
    t->au_has_vcl = t->au_key = 0;
    t->sb_len = 0;
    t->sb_scan = 0;
    h264_release_queue( t );
    if (t->dec && t->vb->flush) t->vb->flush( t->dec );
    t->draining = 0;
    t->no_pts_seen = 0;
    t->have_last_out = 0;
    pthread_mutex_unlock( &t->lock );
    return STATUS_SUCCESS;
}
