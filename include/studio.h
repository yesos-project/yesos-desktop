#ifndef STUDIO_H
#define STUDIO_H

#include "types.h"

// The sound studio's analysis (src/studio.c): an integer FFT and the logarithmic bands of the
// SPECTRUM element. Integer only (no float or double anywhere). Not re-entrant: hart 0 only.
//
// studio_fft: in place, radix 2, decimation in time, n = 2^log2n points (1..STUDIO_FFT_LOG2),
// twiddles from the 1024-point Q15 sine table (src/sine_q15.c), each product rounded half up.
// No scaling: inputs within +-2^15 give outputs within +-2^(15 + log2n).
//
// studio_power: the frames (stereo, interleaved) mixed to mono ((L + R) / 2, truncated toward
// zero), times a Hann window (w[i] = (32767 - cos(2 pi i / N)) / 2 in Q15, floor), N = STUDIO_FFT_N
// points (missing frames are 0), through studio_fft; power[k] = re^2 + im^2 for k = 0..N/2 - 1.
//
// The bands: `bands` of them (STUDIO_BANDS_MIN..STUDIO_BANDS_MAX), whatever the rate, with edges
// spaced evenly in log frequency from STUDIO_F_LO to STUDIO_F_HI Hz: edge k is studio_edge(k, bands, 2).
// Band b holds the bins k (1..N/2 - 1) with edge(b) <= k * rate / N < edge(b + 1); a band with no bin
// takes the one nearest its centre (edge 2b + 1 of 2 * bands); a band that starts at or above rate / 2
// is empty. Its power is the sum of its bins'.
//
// studio_level: a power as a level 0..1000 over STUDIO_DB_RANGE dB, 1000 being the power a full-scale
// sine (amplitude 32767 in both channels) puts in its band: 1000 + (log2(p) - log2(p0)) * 1000 *
// 10 log10(2) / STUDIO_DB_RANGE, log2 in 1/256ths (studio_log2), clamped; 0 for p = 0.

#define STUDIO_FFT_LOG2   10
#define STUDIO_FFT_N      (1U << STUDIO_FFT_LOG2)
#define STUDIO_BANDS_MIN  4
#define STUDIO_BANDS_MAX  32
#define STUDIO_F_LO       25
#define STUDIO_F_HI       24000
#define STUDIO_DB_RANGE   60
// p0: 3/32 * N^2 * 32767^2, the energy of a full-scale sine's main lobe through the Hann window.
#define STUDIO_P0         ((U64)3 * STUDIO_FFT_N * STUDIO_FFT_N / 32 * 32767ULL * 32767ULL)

U0  studio_fft(I32* re, I32* im, U32 log2n);
U0  studio_power(const I16* stereo, U32 frames, U64* power);
U32 studio_edge(U32 k, U32 n, U32 sub);           // Hz: STUDIO_F_LO * (F_HI / F_LO)^(k / (n * sub)) (see studio.c)
U0  studio_bands(const U64* power, U32 rate, U32 bands, I16* level);
I32 studio_log2(U64 p);                            // log2(p) in 1/256ths; p > 0
I32 studio_level(U64 p);

#endif // STUDIO_H
