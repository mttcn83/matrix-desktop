/* English CTC forward and checkpoint replay. Caller owns all storage.
 * Compile as C11 with IEEE arithmetic, never -ffast-math.
 */
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if defined(_WIN32)
#define PUBLIC __declspec(dllexport)
#else
#define PUBLIC __attribute__((visibility("default")))
#endif

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__)) && !defined(NO_SIMD)
#include <immintrin.h>
#define HAVE_AVX2 1
#endif

/* Updating right-to-left preserves every predecessor in the same score row.
 * Two sentinel cells before score[0] are supplied by the caller.
 * Strict comparisons give ties to stay before step before jump.
 */
static inline void cell(const float *row, const intptr_t *states, const double *skip,
                        double *score, uint8_t *trace, ptrdiff_t i)
{
    const double stay = score[i], step = score[i-1];
    const double jump = score[i-2] + skip[i];
    const double best = step > stay ? step : stay;
    if (trace) trace[i] = jump > best ? 2 : (step > stay);
    score[i] = (jump > best ? jump : best) + row[states[i]];
}

#if HAVE_AVX2
/* Expand four predicate bits to one decision byte per state. */
static inline uint32_t spread(unsigned bits)
{
    return (bits * 0x00204081U) & 0x01010101U;
}

__attribute__((target("avx2")))
static void advance_avx(const float *rows, const intptr_t *states, const double *skip,
                        double *score, uint8_t *trace,
                        ptrdiff_t frames, ptrdiff_t width, ptrdiff_t columns)
{
    for (ptrdiff_t t=0; t<frames; ++t) {
        const float *row = rows + t*columns;
        uint8_t *out = trace ? trace + t*width : NULL;
        ptrdiff_t n = width;
        /* Group label, blank, label, blank even when replay starts mid-pair. */
        if (states[n-1] != 0) cell(row, states, skip, score, out, --n);
        while (n >= 4) {
            n -= 4;
            __m256d stay = _mm256_loadu_pd(score+n);
            __m256d step = _mm256_loadu_pd(score+n-1);
            __m256d jump = _mm256_add_pd(_mm256_loadu_pd(score+n-2), _mm256_loadu_pd(skip+n));
            __m256d best = _mm256_max_pd(step, stay);
            __m256d emission = _mm256_setr_pd(row[states[n]], row[0], row[states[n+2]], row[0]);
            if (out) {
                unsigned s = _mm256_movemask_pd(_mm256_cmp_pd(step, stay, _CMP_GT_OQ));
                unsigned j = _mm256_movemask_pd(_mm256_cmp_pd(jump, best, _CMP_GT_OQ));
                uint32_t steps = spread(s & ~j) | (spread(j) << 1);
                memcpy(out+n, &steps, sizeof(steps));
            }
            _mm256_storeu_pd(score+n, _mm256_add_pd(_mm256_max_pd(jump, best), emission));
        }
        while (n) cell(row, states, skip, score, out, --n);
    }
}
#endif

PUBLIC int pico_ctc_advance_v1(
    const float *restrict rows, const intptr_t *restrict states,
    const double *restrict skip, double *restrict padded, uint8_t *restrict trace,
    ptrdiff_t frames, ptrdiff_t width, ptrdiff_t columns)
{
    if (!rows || !states || !skip || !padded || frames <= 0 || width <= 0 ||
        (columns != 32 && columns != 33)) return 0;
    for (ptrdiff_t i=0; i<width; ++i) {
        if (states[i] < 0 || states[i] >= columns) return 0;
        if (i && (states[i] == 0) == (states[i-1] == 0)) return 0;
    }

    double *score = padded + 2;
#if HAVE_AVX2
    if (__builtin_cpu_supports("avx2")) {
        advance_avx(rows, states, skip, score, trace, frames, width, columns);
        return 1;
    }
#endif
    for (ptrdiff_t t=0; t<frames; ++t) {
        const float *row = rows + t*columns;
        uint8_t *out = trace ? trace + t*width : NULL;
        for (ptrdiff_t i=width-1; i>=0; --i)
            cell(row, states, skip, score, out, i);
    }
    return 1;
}
