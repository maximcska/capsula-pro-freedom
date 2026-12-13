#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

#define M 14
#define N ((1 << M) - 1)   /* 16383 */
#define T 8
#define POLY 0x402b        /* x^14 + x^5 + x^3 + x + 1 */

static uint16_t alpha_to[N + 1];
static int16_t index_of[N + 1];

static void init_gf(void) {
    uint32_t x = 1;
    index_of[0] = -1;
    for (int i = 0; i < N; i++) {
        alpha_to[i] = (uint16_t)x;
        index_of[x] = (int16_t)i;
        x <<= 1;
        if (x & (1u << M)) x ^= POLY;
    }
    alpha_to[N] = 1;
}

static inline uint16_t gf_mul(uint16_t a, uint16_t b) {
    if (!a || !b) return 0;
    int s = index_of[a] + index_of[b];
    if (s >= N) s -= N;
    return alpha_to[s];
}

static inline uint16_t gf_inv(uint16_t a) {
    return alpha_to[(N - index_of[a]) % N];
}

static int compute_syndromes(const uint8_t *cw, uint16_t S[2 * T + 1]) {
    int nonzero = 0;
    for (int j = 1; j <= 2 * T; j++) {
        uint16_t root = alpha_to[j];
        uint16_t val = 0;
        for (int k = 0; k < 528; k++) {
            uint8_t b = cw[k];
            for (int bit = 7; bit >= 0; bit--) {
                val = gf_mul(val, root) ^ ((b >> bit) & 1);
            }
        }
        S[j] = val;
        if (val) nonzero = 1;
    }
    return nonzero;
}

static int bch8_decode(uint8_t *cw) {
    uint16_t S[2 * T + 1];
    if (!compute_syndromes(cw, S)) return 0;

    uint16_t C[2 * T + 2] = {0}, B[2 * T + 2] = {0}, Tpoly[2 * T + 2];
    C[0] = 1; B[0] = 1;
    int L = 0, m = 1;
    uint16_t b = 1;
    for (int n = 0; n < 2 * T; n++) {
        uint16_t d = S[n + 1];
        for (int i = 1; i <= L; i++) {
            d ^= gf_mul(C[i], S[n + 1 - i]);
        }
        if (d == 0) {
            m++;
        } else {
            memcpy(Tpoly, C, sizeof(Tpoly));
            uint16_t coef = gf_mul(d, gf_inv(b));
            for (int i = 0; i <= 2 * T - m; i++) {
                if (B[i]) C[i + m] ^= gf_mul(coef, B[i]);
            }
            if (2 * L <= n) {
                L = n + 1 - L;
                memcpy(B, Tpoly, sizeof(B));
                b = d;
                m = 1;
            } else {
                m++;
            }
        }
    }
    if (L > T) return -1;

    int found = 0;
    for (int p = 0; p < 528 * 8; p++) {
        uint16_t x = alpha_to[(N - p) % N];
        uint16_t xp = 1, sum = 0;
        for (int i = 0; i <= L; i++) {
            sum ^= gf_mul(C[i], xp);
            xp = gf_mul(xp, x);
        }
        if (sum == 0) {
            int byte_idx = 527 - (p / 8);
            int bit_idx = p % 8;
            cw[byte_idx] ^= (uint8_t)(1u << bit_idx);
            found++;
        }
    }
    if (found != L) return -2;
    return found;
}

int main(int argc, char **argv) {
    const char *in_path = (argc > 1) ? argv[1] : "dumps/nand_full.bin";
    const char *out_path = (argc > 2) ? argv[2] : "local/extracted/boot_a_bch_clean.img";
    init_gf();
    FILE *f = fopen(in_path, "rb");
    if (!f) { perror(in_path); return 1; }

    const uint32_t mpolys[8] = {0x402b, 0x4647, 0x4941, 0x4f21, 0x5591, 0x6389, 0x6b55, 0x6ce5};
    uint8_t g[120] = {0};
    g[0] = 1;
    int gdeg = 0;
    for (int i = 0; i < 8; i++) {
        uint8_t ng[120] = {0};
        for (int a = 0; a <= gdeg; a++) {
            if (!g[a]) continue;
            for (int b = 0; b <= 14; b++) {
                if ((mpolys[i] >> b) & 1) ng[a + b] ^= 1;
            }
        }
        memcpy(g, ng, sizeof(g));
        gdeg += 14;
    }

    uint8_t s0[528], s1[528];
    fseek(f, 1536L * 4352, SEEK_SET);
    if (fread(s0, 1, 528, f) != 528 || fread(s1, 1, 528, f) != 528) return 2;

    uint8_t rem[112] = {0};
    for (int k = 0; k < 514; k++) {
        for (int bit = 7; bit >= 0; bit--) {
            uint8_t inb = (s0[k] >> bit) & 1;
            uint8_t top = rem[111] ^ inb;
            for (int j = 111; j > 0; j--) rem[j] = rem[j - 1] ^ (top ? g[j] : 0);
            rem[0] = top ? g[0] : 0;
        }
    }
    uint8_t mask[14] = {0};
    for (int k = 0; k < 14; k++) {
        uint8_t b = 0;
        for (int bit = 7; bit >= 0; bit--) {
            b |= (uint8_t)(rem[111 - (k * 8 + (7 - bit))] << bit);
        }
        mask[k] = s0[514 + k] ^ b;
    }
    printf("ECC XOR mask: ");
    for (int k = 0; k < 14; k++) printf("%02x", mask[k]);
    printf("\n");

    for (int k = 0; k < 14; k++) s1[514 + k] ^= mask[k];
    uint16_t S[2 * T + 1];
    printf("Verify sector 1 syndromes nonzero: %d\n", compute_syndromes(s1, S));

    FILE *out = fopen(out_path, "wb");
    if (!out) { perror(out_path); return 1; }
    int total_fixed = 0, total_unfix = 0, sectors_fixed = 0;
    fseek(f, 6656L * 4352, SEEK_SET);
    for (int p = 0; p < 1965; p++) {
        uint8_t raw[4352];
        if (fread(raw, 1, 4352, f) != 4352) break;
        for (int s = 0; s < 8; s++) {
            uint8_t cw[528];
            memcpy(cw, raw + s * 528, 528);
            for (int k = 0; k < 14; k++) cw[514 + k] ^= mask[k];
            int rc = bch8_decode(cw);
            if (rc > 0) { total_fixed += rc; sectors_fixed++; }
            else if (rc < 0) { total_unfix++; }
            fwrite(cw, 1, 512, out);
        }
    }
    fclose(out);
    fclose(f);
    printf("boot_a BCH-8 decode: fixed %d bitflips in %d sectors, uncorrectable=%d\n",
           total_fixed, sectors_fixed, total_unfix);
    return 0;
}
