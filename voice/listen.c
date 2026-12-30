// One line of context words, then little-endian 16 kHz mono samples. One JSON array per hearing.
#include "tinyasr.h"
#include <stdio.h>
#include <stdint.h>

int main(void) {
    char error[512], words[4096];
    if (!fgets(words, sizeof words, stdin)) return 1;
    tinyasr_models *models = tinyasr_load_file("tr-az.tzf", "vad.onnx", error, sizeof error);
    if (!models) return 1;
    tinyasr_set_threads(models, 4);
    tinyasr_file *passes[2];
    for (int i = 0; i < 2; i++) {
        passes[i] = tinyasr_file_new(models, "tr", 0, error, sizeof error);
        if (!passes[i]) return 1;
    }
    tinyasr_file_set_context(passes[1], words, NULL, NULL, 0);
    int16_t samples[8192];
    float pcm[8192];
    size_t count;
    while ((count = fread(samples, sizeof *samples, 8192, stdin))) {
        for (size_t j = 0; j < count; j++) pcm[j] = samples[j] / 32768.f;
        for (int i = 0; i < 2; i++) tinyasr_file_push(passes[i], pcm, count);
    }
    if (ferror(stdin)) return 1;
    for (int i = 0; i < 2; i++) {
        tinyasr_file_finish(passes[i]);
        const char *part;
        while ((part = tinyasr_file_next(passes[i]))) puts(part);
        puts("null");
        tinyasr_file_free(passes[i]);
    }
    tinyasr_free(models);
    return 0;
}
