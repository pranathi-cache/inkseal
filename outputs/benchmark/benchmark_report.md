# INKSEAL benchmark report

Embedding strength Δ = 15.0. Same encrypted payload bits for every mode and image.

## 1. Lossless verification (unmodified PNG)

| Image | Mode | PSNR dB | SSIM | Capacity bits | Payload bits | Embed ms | Status |
|---|---|---|---|---|---|---|---|
| astronaut.png | checkerboard | 48.763 | 0.99399 | 16384 | 1584 | 98.8 | verified |
| astronaut.png | hybrid | 48.821 | 0.99401 | 16384 | 1584 | 86.4 | verified |
| astronaut.png | dct | 48.726 | 0.9939 | 16384 | 1584 | 85.1 | verified |
| astronaut_512.png | checkerboard | 48.763 | 0.99399 | 16384 | 1584 | 85.6 | verified |
| astronaut_512.png | hybrid | 48.821 | 0.99401 | 16384 | 1584 | 97.3 | verified |
| astronaut_512.png | dct | 48.726 | 0.9939 | 16384 | 1584 | 85.1 | verified |
| camera_512_gray.png | checkerboard | 50.115 | 0.9909 | 16384 | 1584 | 31.7 | verified |
| camera_512_gray.png | hybrid | 50.109 | 0.99089 | 16384 | 1584 | 32.0 | verified |
| camera_512_gray.png | dct | 50.101 | 0.99086 | 16384 | 1584 | 31.2 | verified |
| camera_gray.png | checkerboard | 50.115 | 0.9909 | 16384 | 1584 | 34.5 | verified |
| camera_gray.png | hybrid | 50.109 | 0.99089 | 16384 | 1584 | 33.6 | verified |
| camera_gray.png | dct | 50.101 | 0.99086 | 16384 | 1584 | 31.5 | verified |
| coffee.png | checkerboard | 48.806 | 0.99434 | 15000 | 1584 | 59.7 | verified |
| coffee.png | hybrid | 48.838 | 0.99435 | 15000 | 1584 | 59.3 | verified |
| coffee.png | dct | 48.748 | 0.99424 | 15000 | 1584 | 59.0 | verified |
| synthetic_384x256.png | checkerboard | 46.338 | 0.98619 | 6144 | 1584 | 31.3 | verified |
| synthetic_384x256.png | hybrid | 46.312 | 0.98609 | 6144 | 1584 | 31.6 | verified |
| synthetic_384x256.png | dct | 46.28 | 0.98601 | 6144 | 1584 | 33.3 | verified |
| synthetic_rgba.png | checkerboard | 49.425 | 0.99302 | 10528 | 1584 | 75.2 | verified |
| synthetic_rgba.png | hybrid | 49.435 | 0.99303 | 10528 | 1584 | 80.8 | verified |
| synthetic_rgba.png | dct | 49.175 | 0.99264 | 10528 | 1584 | 89.3 | verified |
| synthetic_rgba_384x256.png | checkerboard | 46.463 | 0.98618 | 5484 | 1584 | 37.8 | verified |
| synthetic_rgba_384x256.png | hybrid | 46.416 | 0.98604 | 5484 | 1584 | 38.4 | verified |
| synthetic_rgba_384x256.png | dct | 46.389 | 0.98596 | 5484 | 1584 | 36.7 | verified |
| synthetic_texture.png | checkerboard | 49.425 | 0.99302 | 12288 | 1584 | 62.6 | verified |
| synthetic_texture.png | hybrid | 49.435 | 0.99303 | 12288 | 1584 | 62.6 | verified |
| synthetic_texture.png | dct | 49.175 | 0.99264 | 12288 | 1584 | 64.1 | verified |

### Means per mode

| Mode | mean PSNR dB | mean SSIM | mean embed ms | authenticated |
|---|---|---|---|---|
| checkerboard | 48.69 | 0.9914 | 57.5 | 9/9 |
| hybrid | 48.70 | 0.9914 | 58.0 | 9/9 |
| dct | 48.60 | 0.9912 | 57.3 | 9/9 |

## 2. Robustness probing (experimental, opaque images only)

Mean bit-error rate of the framed bitstream (0 % = perfect, ~50 % = random) and number of images whose metadata still authenticated.

| Distortion | checkerboard BER % / auth | hybrid BER % / auth | dct BER % / auth |
|---|---|---|---|
| none (lossless) | 0.0 / 7/7 | 0.0 / 7/7 | 0.0 / 7/7 |
| gaussian noise sigma=1 | 0.0 / 7/7 | 0.0 / 7/7 | 0.0 / 7/7 |
| gaussian noise sigma=2 | 0.0 / 7/7 | 0.0 / 7/7 | 0.0 / 7/7 |
| gaussian noise sigma=5 | 5.8 / 0/7 | 5.6 / 0/7 | 5.7 / 0/7 |
| JPEG q=95 | 0.0 / 7/7 | 0.0 / 6/7 | 0.0 / 7/7 |
| JPEG q=90 | 0.1 / 2/7 | 0.0 / 6/7 | 0.0 / 7/7 |
| JPEG q=75 | 4.4 / 0/7 | 1.3 / 2/7 | 0.0 / 6/7 |
| JPEG q=50 | 33.1 / 0/7 | 26.7 / 0/7 | 26.4 / 0/7 |
| resize 0.9 and back | 17.6 / 0/7 | 17.8 / 0/7 | 16.8 / 0/7 |
| resize 0.5 and back | 48.4 / 0/7 | 48.3 / 0/7 | 49.3 / 0/7 |
| crop 3px top-left | 49.6 / 0/7 | 48.5 / 0/7 | 48.7 / 0/7 |
| crop 8px top-left (grid-aligned) | 49.3 / 0/7 | 49.3 / 0/7 | 49.3 / 0/7 |
| crop 16px bottom/right (grid-aligned) | 41.7 / 0/7 | 41.6 / 0/7 | 41.7 / 0/7 |
| brightness +10 | 0.0 / 6/7 | 0.0 / 6/7 | 0.0 / 6/7 |
| brightness +30 | 0.7 / 5/7 | 0.7 / 5/7 | 0.7 / 5/7 |
| contrast x1.1 | 0.4 / 3/7 | 0.5 / 3/7 | 0.4 / 3/7 |
| contrast x1.3 | 12.9 / 0/7 | 12.8 / 0/7 | 12.1 / 0/7 |

These numbers describe the tested images only and do not establish superiority of any mode or general robustness.
