# Mathematical foundations

Notation: block `x[m,n]`, `m,n ∈ {0..N−1}`, `N = 8`; coefficients `X[u,v]`; embedding step Δ; bit `b ∈ {0,1}`.

## DCT-II (orthonormal)

X[u,v] = α(u) α(v) Σₘ Σₙ x[m,n] cos(π(2m+1)u / 2N) cos(π(2n+1)v / 2N),
α(0) = √(1/N), α(k>0) = √(2/N).

In matrix form X = C x Cᵀ with C Cᵀ = I, so x = Cᵀ X C and Σx² = ΣX² (Parseval). X[0,0] = N · mean(x) = 8 · mean(x) for N = 8.
Low (u+v ≤ 2), mid (3 ≤ u+v ≤ 6) and high (u+v ≥ 7) frequency bands are used in the UI.

## DST-II (orthonormal)

X[u,v] = β(u) β(v) Σₘ Σₙ x[m,n] sin(π(2m+1)(u+1) / 2N) sin(π(2n+1)(v+1) / 2N),
β(k) = √(2/N) for k < N−1, β(N−1) = √(1/N).

Differences from DCT: sine basis (zero at the block boundary, no constant basis function so no DC term), index offset k+1,
different edge normalisation. A flat block has all its energy in X[0,0] under DCT but is spread over several coefficients under DST.
Hybrid transform: X = D_s x C_cᵀ (DST on columns, DCT on rows), inverse x = D_sᵀ X C_c.

## QIM

Lattice Δℤ split by parity. Embedding: k = 2·round((c/Δ − b)/2) + b, c′ = Δk, so k ≡ b (mod 2) and |c′ − c| ≤ Δ.
Decoding: b̂ = round(c′/Δ) mod 2. Correct whenever the received coefficient satisfies |c̃ − c′| < Δ/2.
Per-pixel effect of changing one coefficient by δ is δ · basis(m,n), with |basis| ≤ 1/4 for an 8×8 orthonormal 2-D basis, so a
single coefficient change of ≤ Δ changes a pixel by ≤ Δ/4.

## AES-GCM

Counter-mode encryption with GHASH authentication: (C, T) = GCM-Encrypt_K(IV, P, A). Decryption releases P only if the
128-bit tag T verifies over (A, C); a forgery succeeds with probability ≈ 2⁻¹²⁸ per attempt. Nonce reuse under one key is
catastrophic; each message uses a fresh random salt (hence a fresh key) and a fresh random 96-bit nonce.

## PBKDF2

DK = PBKDF2(PRF = HMAC-SHA256, P, S, c = 600 000, dkLen = 32): T₁ = U₁ ⊕ … ⊕ U_c with U₁ = PRF(P, S ‖ 1), U_j = PRF(P, U_{j−1}).
Cost per guess scales linearly with c; attacker effort is dominated by password entropy.

## PSNR, MSE

MSE = (1/HW·C) ΣΣ (a − b)²; PSNR = 10 log₁₀(255² / MSE) dB (∞ if MSE = 0).

## SSIM

SSIM(x,y) = ((2μₓμᵧ + c₁)(2σₓᵧ + c₂)) / ((μₓ² + μᵧ² + c₁)(σₓ² + σᵧ² + c₂)), c₁ = (0.01·255)², c₂ = (0.03·255)²,
computed over sliding 7×7 windows (scikit-image) and averaged. Both metrics measure visual similarity only.

## Capacity

E = #(complete 8×8 blocks with all 64 alpha values = 255); capacity = 4E bits; required = 32 + 8(16 + 12 + L + 16) bits,
where L is the metadata JSON length. Example: 512×512 opaque → E = 4096 → 16 384 bits (2 048 B).
