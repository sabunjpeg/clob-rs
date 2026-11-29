#ifndef CLOB_PIPELINE_EVAL_H
#define CLOB_PIPELINE_EVAL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Inputs are immutable byte slices. Output roots are two distinct 32-byte buffers.
   Call from one owner thread at a time; the library never retains caller pointers.
   NULL creation or a nonzero admission/block result indicates an input error.
   A rejected call changes neither the evaluator state nor the output buffers. */
void *clob_eval_new(const uint8_t *manifest, size_t len, uint8_t *state_out,
                    uint8_t *receipts_out);
int32_t clob_eval_validate(uint64_t markets, const uint8_t *body, size_t len);
int32_t clob_eval_block(void *handle, const uint8_t *body, size_t len,
                        uint8_t *state_out, uint8_t *receipts_out, uint64_t *fills);
void clob_eval_free(void *handle);

#ifdef __cplusplus
}
#endif

#endif
