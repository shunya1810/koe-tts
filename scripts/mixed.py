"""Generate a modified local copy of the pinned MIT quantizer."""

import sys
from pathlib import Path

src, out = map(Path, sys.argv[1:])
code = (src / "tools/quantize.cpp").read_text()
mark = "if (target == GGML_TYPE_COUNT) {"
assert code.count(mark) == 1
insert = """
        // koe: preserve 1D norms and biases. Optionally retain BF16
        // for predictor and embeddings. Choose policy only for this tool.
        const char * policy = getenv("KOE_POLICY");
        if (!policy || n_dims < 2) {
            target = GGML_TYPE_COUNT;
        } else if (!strcmp(policy, "half")) {
            target = GGML_TYPE_F16;
        } else if (!strcmp(policy, "B") || !strcmp(policy, "C") || !strcmp(policy, "E") || !strcmp(policy, "F")) {
            const bool predictor = strncmp(name, "code_pred.", 10) == 0;
            if (is_embed(name) || strstr(name, "lm_head.") || strstr(name, "codec_head.")) {
                target = GGML_TYPE_BF16;
            } else if (predictor) {
                target = !strcmp(policy, "F") ? GGML_TYPE_Q4_0 : (!strcmp(policy, "E") ? GGML_TYPE_Q8_0 : GGML_TYPE_BF16);
            } else {
                target = !strcmp(policy, "B") ? GGML_TYPE_Q8_0 : GGML_TYPE_Q4_0;
            }
        } else {
            fprintf(stderr, "Unknown KOE_POLICY\\n");
            return 1;
        }

        """
out.write_text(code.replace(mark, insert + mark))
