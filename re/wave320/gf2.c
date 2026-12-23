/* SPDX-License-Identifier: MIT */
/* gf2_solve: one solution of a GF(2) system whose columns are sorted cheapest first; as few of the dear ones as elimination leaves.
 * row: nr rows of nw 64-bit words, bits 0..nc-1 the columns, bit nc the right side; destroyed. x: nw words, the solution.
 * Returns the number of rows that cannot be met. */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int gf2_solve(uint64_t *row, int nr, int nw, int nc, uint64_t *x)
{
	int *at = malloc(sizeof(int) * (size_t)(nc + 1)), bad = 0, r, w, q;
	const int rw = nc >> 6;
	const uint64_t rb = 1ull << (nc & 63);

	if (!at)
		return -1;
	for (q = 0; q <= nc; q++)
		at[q] = -1;
	for (r = 0; r < nr; r++) {
		uint64_t *p = row + (size_t)r * nw;

		for (w = 0;;) {
			while (w < nw && !p[w])
				w++;
			q = w < nw ? w * 64 + __builtin_ctzll(p[w]) : nc + 1;
			if (q >= nc) {
				bad += q == nc;
				break;
			}
			if (at[q] < 0) {
				at[q] = r;
				break;
			}
			const uint64_t *b = row + (size_t)at[q] * nw;
			for (int k = w; k < nw; k++)
				p[k] ^= b[k];
		}
	}
	memset(x, 0, sizeof(*x) * (size_t)nw);
	for (q = nc - 1; q >= 0; q--) {
		uint64_t a = 0;
		const uint64_t *b;

		if (at[q] < 0)
			continue;
		b = row + (size_t)at[q] * nw;
		for (w = q >> 6; w < nw; w++)
			a ^= b[w] & x[w];
		if ((__builtin_popcountll(a) & 1) ^ !!(b[rw] & rb))
			x[q >> 6] |= 1ull << (q & 63);
	}
	free(at);
	return bad;
}

/* gf2_build: the rows gf2_solve wants. h: the check matrix's columns, packed, hw words each. Column c of the system is, for c < na * nd, the sum of the columns
 * p[a][b] with d[a][b][k] set (a = c / nd, k = c % nd, b < w); after those, the single columns one[]. order: the system's columns, cheapest first; rhs: nr bytes. */
void gf2_build(const uint64_t *h, int hw, const int64_t *p, const uint8_t *d, int na, int w, int nd, const int64_t *one, const int64_t *order,
	       int nc, const uint8_t *rhs, int nr, int nw, uint64_t *row)
{
	uint64_t v[64];

	memset(row, 0, sizeof(*row) * (size_t)nr * (size_t)nw);
	if (hw > 64)
		return;
	for (int i = 0; i < nc; i++) {
		int64_t c = order[i];
		const uint64_t *u = v, bit = 1ull << (i & 63);

		if (c < (int64_t)na * nd) {
			int64_t a = c / nd, k = c % nd;

			memset(v, 0, sizeof(*v) * (size_t)hw);
			for (int b = 0; b < w; b++)
				if (d[(a * w + b) * nd + k])
					for (int q = 0; q < hw; q++)
						v[q] ^= h[p[a * w + b] * hw + q];
		} else {
			u = h + one[c - (int64_t)na * nd] * hw;
		}
		for (int q = 0; q < hw; q++)
			for (uint64_t m = u[q]; m; m &= m - 1)
				row[(size_t)(q * 64 + __builtin_ctzll(m)) * nw + (i >> 6)] |= bit;
	}
	for (int r = 0; r < nr; r++)
		if (rhs[r])
			row[(size_t)r * nw + (nc >> 6)] |= 1ull << (nc & 63);
}
