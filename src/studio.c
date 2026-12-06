// ============================================================================
// YesOS Desktop - the sound studio's analysis (see studio.h): an integer
// radix-2 FFT and the logarithmic bands of the SPECTRUM element. Written new,
// with the reference tree's eml_fft.c (Cooley-Tukey, bit reversal, then the
// butterflies stage by stage) as the guide, on 32-bit integers and the Q15
// sine table instead of its 128-bit fixed point. Integer only. Hart 0 only:
// the work buffers are static. tools/test_studio_host.py checks it against
// numpy on known tones.
// ============================================================================

#include "studio.h"

extern const I16 g_sine_q15[1024];

static I32 sin_q(U32 a) { return g_sine_q15[a & 1023]; }
static I32 cos_q(U32 a) { return g_sine_q15[(a + 256) & 1023]; }
static I32 q15(I64 v) { return (I32)((v + 16384) >> 15); }       // rounded, half up (arithmetic shift)

U0 studio_fft(I32* re, I32* im, U32 log2n) {
    if (!re || !im || log2n < 1 || log2n > STUDIO_FFT_LOG2) return;
    U32 n = 1U << log2n;
    for (U32 i = 0, j = 0; i < n - 1; i++) {                 // bit reversal
        if (i < j) {
            I32 t = re[i]; re[i] = re[j]; re[j] = t;
            t = im[i]; im[i] = im[j]; im[j] = t;
        }
        U32 k = n >> 1;
        while (k <= j) { j -= k; k >>= 1; }
        j += k;
    }
    for (U32 len = 2; len <= n; len <<= 1) {                 // the butterflies
        U32 half = len >> 1, step = 1024 / len;              // twiddle w^j = e^(-2 pi i j / len): index j * step
        for (U32 i = 0; i < n; i += len) {
            for (U32 j = 0; j < half; j++) {
                I64 c = cos_q(j * step), s = sin_q(j * step);
                I32* ar = &re[i + j]; I32* ai = &im[i + j];
                I32* br = &re[i + j + half]; I32* bi = &im[i + j + half];
                I32 tr = q15((I64)*br * c + (I64)*bi * s);    // b * (c - i s)
                I32 ti = q15((I64)*bi * c - (I64)*br * s);
                *br = *ar - tr; *bi = *ai - ti;
                *ar = *ar + tr; *ai = *ai + ti;
            }
        }
    }
}

static I32 s_re[STUDIO_FFT_N], s_im[STUDIO_FFT_N];

U0 studio_power(const I16* stereo, U32 frames, U64* power) {
    if (!power) return;
    for (U32 i = 0; i < STUDIO_FFT_N; i++) {
        I32 m = 0;
        if (stereo && i < frames) m = ((I32)stereo[2 * i] + (I32)stereo[2 * i + 1]) / 2;
        I32 w = (32767 - cos_q(i * (1024 / STUDIO_FFT_N))) >> 1;
        s_re[i] = (I32)(((I64)m * w) >> 15);
        s_im[i] = 0;
    }
    studio_fft(s_re, s_im, STUDIO_FFT_LOG2);
    for (U32 k = 0; k < STUDIO_FFT_N / 2; k++)
        power[k] = (U64)((I64)s_re[k] * s_re[k]) + (U64)((I64)s_im[k] * s_im[k]);
}

// 2^(i / 16) in Q16, i = 0..16; between two entries a straight line.
static const U32 s_exp2[17] = {
    65536, 68438, 71468, 74632, 77936, 81386, 84990, 88752, 92682,
    96785, 101070, 105545, 110218, 115098, 120194, 125515, 131072
};

// log2(F_HI / F_LO) = log2(960) in 1/256ths, rounded.
#define STUDIO_SPAN_Q8 2536

U32 studio_edge(U32 k, U32 n, U32 sub) {
    if (!n || !sub) return STUDIO_F_LO;
    U32 q = (U32)((U64)STUDIO_SPAN_Q8 * k / ((U64)n * sub));
    U32 f = q & 255, i = f >> 4;
    U64 m = s_exp2[i] + (U64)(s_exp2[i + 1] - s_exp2[i]) * (f & 15) / 16;
    return (U32)(((U64)STUDIO_F_LO << (q >> 8)) * m >> 16);
}

I32 studio_log2(U64 p) {
    if (!p) return 0;
    I32 b = 63;
    while (!(p >> b)) b--;
    U32 f = b >= 8 ? (U32)(p >> (b - 8)) & 255 : (U32)(p << (8 - b)) & 255;   // the 8 bits after the top one
    return b * 256 + (I32)f + (I32)((f * (256 - f) * 88) >> 16);   // log2(1 + x) ~ x + 0.343 x (1 - x)
}

I32 studio_level(U64 p) {
    if (!p) return 0;
    I64 d = (I64)studio_log2(p) - studio_log2(STUDIO_P0);
    I64 v = 1000 + d * 30103 / (STUDIO_DB_RANGE * 2560);    // 10 log10(2) = 3.0103 dB a factor of two
    return v < 0 ? 0 : v > 1000 ? 1000 : (I32)v;
}

U0 studio_bands(const U64* power, U32 rate, U32 bands, I16* level) {
    if (!level) return;
    if (bands > STUDIO_BANDS_MAX) bands = STUDIO_BANDS_MAX;
    for (U32 b = 0; b < bands; b++) level[b] = 0;
    if (!power || !rate || bands < STUDIO_BANDS_MIN) return;
    const U64 N = STUDIO_FFT_N;
    for (U32 b = 0; b < bands; b++) {
        U64 lo = studio_edge(b, bands, 1), hi = studio_edge(b + 1, bands, 1);
        if (2 * lo >= rate) continue;                        // above what this rate carries
        U64 k0 = (lo * N + rate - 1) / rate, k1 = (hi * N + rate - 1) / rate;   // bins in [lo, hi)
        if (k0 < 1) k0 = 1;
        if (k1 > N / 2) k1 = N / 2;
        U64 sum = 0;
        if (k0 >= k1) {                                      // narrower than a bin: the nearest to its centre
            U64 k = ((U64)studio_edge(2 * b + 1, bands, 2) * N * 2 + rate) / (2 * rate);
            if (k < 1) k = 1;
            if (k > N / 2 - 1) k = N / 2 - 1;
            sum = power[k];
        } else {
            for (U64 k = k0; k < k1; k++) sum += power[k];
        }
        level[b] = (I16)studio_level(sum);
    }
}
